"""Verify chooses affected behavior. Composer binds its choices to files and approved runners."""
import ast
import json
import sys
from pathlib import Path, PurePosixPath

from . import change_impact, verify_reuse
from .check_detection import discover
from .check_safety import validate_args
from .model_context import Prompt, part
from .text_formats import handoff

BOUNDARY = (
    "Stay within the changed behavior of this Story. Trace imports both ways: what the changed code uses "
    "and what uses it. Follow the affected contracts transitively, including callers, re-exports, shared "
    "fixtures, configuration, dynamic bindings and integration boundaries. An import alone does not make "
    "all behavior of a module relevant. Cover the affected paths and explain any gaps. "
    "Keep unrelated findings separate; do not broaden the task to unrelated code."
)


def prompt(impact, checks):
    return Prompt([
        part("Повторные проверки", "Verify",
             "При возврате изучи журнал Story, причину возврата и изменения после предыдущих проверок. "
             "По каждой команде реши, какие результаты сохранили актуальность и какие проверки нужно "
             "повторить. Обоснуй выбор в reason. Если достаточно прежних замеров, не повторяй команду. "
             "Для reuse выбери attempt_id из списка reuse именно этой проверки. Сверь исходный охват "
             "и результат по verify.json и, если есть, check-scope.json той попытки в журнале. Переносится весь замер "
             "с прежним охватом, включая ошибки. При изменении только карты заново свяжи замеры с её "
             "рёбрами при анализе. Предыдущий вердикт не переносится. Если замер недоступен или недостаточен, "
             "выбери новый запуск. Для закреплённых команд full сохраняет утверждённый охват. "
             'Пример элемента checks · {"id":"test:1","mode":"reuse","attempt_id":"<из списка reuse>"}'),
        part("Охват проверок", "Verify", BOUNDARY + " Inspect the frozen diff, source and test design. "
             "Choose existing test modules covering the fix, regressions and affected dependency paths. "
             "Include every file in required. Respect each test_root and excluded paths. "
             "For lint include changed sources and tests, plus relevant dependencies. "
             "Use impact.json for both versions of the import graph. For broad Python modules look up "
             "test_functions by file in impact.json. Counts refer to definitions, not parameterized cases. "
             "The graph is incomplete by design. "
             "Use read, grep and find to check actual call sites and any languages not indexed. "
             "Do not run commands, edit files or decide the route here. "
             "Return JSON with a free-form reason explaining coverage, exclusions and uncertainties, and "
             "one selection per id. Use files relative to the check's project, no commands, patterns, directories "
             "or flags. Include changed tests as entire modules. For unchanged pytest modules with unrelated "
             "tests choose the affected functions (file.py::test_name or file.py::TestClass::test_name). "
             "Select all parameters together. For Go select files of affected packages. "
             "For a new run use full only when the affected contract requires the entire suite or the runner is fixed. "
             "Use unrelated only for a separate, unaffected project of the same check type. "
             'Example: {"reason":"...","checks":[{"id":"test:1","mode":"files","files":["tests/test_api.py"]},'
             '{"id":"lint:1","mode":"full","files":[]}]}'),
        part("Карта зависимостей", "Git", json.dumps(impact, ensure_ascii=False)),
        part("Доступные проверки", "Composer", json.dumps(checks, ensure_ascii=False))])


def _kind(ctx, item):
    args = item["argv"]
    if not item.get("detected") or item.get("detected") == "Выбрана команда проекта":
        return "fixed"
    if item["language"] == "python" and args[:2] == ["python","-m"]:
        if item["purpose"] == "test":
            choice = ctx.state.get("check_choices", {}).get(item.get("cwd", ".")) or {}
            if choice.get("runner"):
                from .build_checks import _accepts_selectors
                return "pytest" if _accepts_selectors(ctx.workspace / choice["runner"]) else "fixed"
            if args[2] == "pytest":
                return "pytest"
            if args[2] == "unittest" and args[3:] == ["discover", "-s", "tests"]:
                return "unittest"
        elif args[2] in ("ruff", "flake8", "pylint") and args[-1] == ".":
            return "python-lint"
    if item["language"] == "go" and args in (["go","test","./..."], ["go","vet","./..."]):
        return "go"
    if item["language"] == "javascript":
        if item.get("script_revision") and item["purpose"] == "test":
            package = ctx.workspace / item.get("cwd", ".") / "package.json"
            script = json.loads(package.read_text("utf-8-sig"))["scripts"][args[-1]]
            if script in ("vitest run", "jest", "jest --ci", "mocha", "node --test"):
                return "script"
        elif args[-1] == "." and ("eslint" in args or "biome" in args):
            return "js-lint"
        elif args[-2:] in (["vitest","run"], ["jest","--ci"]) or args[-1] == "mocha":
            return "js-test"
    return "fixed"


def specification(ctx, item, key):
    folder = item.get("cwd", ".")
    choice = ctx.state.get("check_choices", {}).get(folder) or {}
    test = item["purpose"] == "test"
    return dict(id=key, purpose=item["purpose"], project=folder,
                test_root="tests" if test and (ctx.state.get("factory",{}).get("ocr_proof")
                          or "unittest" in item["argv"]) else ".",
                runner=_kind(ctx, item), language=item.get("language"),
                excluded=choice.get("ignored", []) if test else [],
                command=item["argv"], revision=item.get("script_revision"))


def discover_checks(ctx, purpose, language, settings):
    matches = discover(ctx.workspace, purpose, language, ctx.commands, directory=settings.get("directory"),
                       preferences=settings)
    scope = getattr(ctx, "item", {}).get("verify_scope") if purpose in ("test", "lint") else None
    if scope:
        if scope["tree"] != ctx.state["snapshot"]["tree"]:
            raise ValueError("Verify snapshot changed.")
        if purpose == "test":
            matches = [item for item in matches if item.get("cwd") == scope["project"]]
        if len(matches) != 1 or not matches[0].get("detected"):
            raise ValueError("Scoped check changed.")
    if purpose == "dast":
        matches = matches or [{"purpose": "dast", "argv": ["passive-har", ".wf-composer/observations/app.har"]}]
        local = []
        root = ctx.workspace.resolve(strict=True)
        for record in matches:
            args = record["argv"]
            if len(args) != 2 or args[0] != "passive-har" or not isinstance(args[1], str):
                raise ValueError("Choose the passive-har profile and a relative local HAR path")
            rel = Path(args[1])
            path = (root / rel).resolve()
            if rel.is_absolute() or rel.drive or not path.is_relative_to(root) or rel.suffix.lower() != ".har":
                raise ValueError("Expected a HAR file inside the task worktree")
            local.append({**record, "argv": [sys.executable, "-I", str(Path(__file__).with_name("passive_har.py")),
                                             str(path)]})
        matches = local
    local = getattr(ctx, "item", {}).get("local_checks", {})
    if not matches and purpose in local:
        from .verify_scope import local_check
        matches = [local_check(ctx, purpose, local[purpose])]
    return matches


def _candidates(ctx, settings):
    prior = list(verify_reuse.history(ctx))
    if ctx.item.get("verify_scope") and not prior:
        return
    for purpose in settings["checks"]:
        if purpose not in ("test", "lint") and not any(c["purpose"] == purpose for _, c, _ in prior):
            continue
        found = discover_checks(ctx, purpose, settings["language"], settings)
        group = []
        for i, item in enumerate(found, 1):
            spec = specification(ctx, item, f"{purpose}:{i}")
            if ctx.item.get("verify_scope"):
                spec["runner"] = "fixed"
            if prior:
                spec["reuse"] = list(verify_reuse.options(ctx, item, spec, prior))
            group.append(spec)
        if purpose in ("test", "lint") or any(s.get("reuse") for s in group):
            yield from group


def _safe(name):
    return isinstance(name, str) and all(seg and (seg[0].isalnum() or seg[0]=="_")
        and all(c.isalnum() or c in "_-. " for c in seg) and seg[-1] not in " ."
        for seg in name.split("/"))


def _selector(file, parts):
    """Only statically declared pytest functions, with all parametrizations together."""
    if not parts:
        return
    if (len(parts) not in (1,2) or not parts[-1].startswith("test")
            or any(not p.isidentifier() for p in parts)):
        raise ValueError("Укажите функцию или метод pytest без параметров.")
    try:
        nodes = ast.parse(file.read_bytes()).body
    except (SyntaxError, ValueError) as exc:
        raise ValueError("Выберите модуль pytest целиком.") from exc
    if len(parts) == 2:
        classes = [n for n in nodes if isinstance(n, ast.ClassDef) and n.name == parts[0]]
        if len(classes) != 1:
            raise ValueError("Класс pytest не найден.")
        nodes = classes[0].body
    functions = [n for n in nodes if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name == parts[-1]]
    if len(functions) != 1:
        raise ValueError("Функция pytest не найдена.")


def validate_selection(root, spec, names, tracked=None):
    if not isinstance(names,list) or not names or not all(isinstance(n,str) for n in names):
        raise ValueError("Укажите список проверяемых файлов.")
    for selector in names:
        name, *parts = selector.split("::")
        if not _safe(name) or parts and spec["runner"] != "pytest":
            raise ValueError("Недопустимый путь или тип теста.")
        relative = (PurePosixPath(spec["project"]) / name).as_posix()
        file = root / relative
        if ((tracked is not None and relative not in tracked) or name != _relative(spec, relative)
                or not file.is_relative_to(root) or file.resolve() != file or not file.is_file()
                or file.stat().st_nlink != 1 or spec["runner"] == "script" and (" " in name or not name.isascii())):
            raise ValueError("Нужен доступный файл выбранного проекта без ссылок и опций: " + name)
        _selector(file, parts)
    return list(dict.fromkeys(names))


def _relative(spec, file):
    root, path = PurePosixPath(spec["project"]), PurePosixPath(file)
    if not path.is_relative_to(root):
        return None
    local = path.relative_to(root)
    if not local.is_relative_to(spec.get("test_root",".")) or any(local.is_relative_to(p) for p in spec["excluded"]):
        return None
    extensions = {"python":(".py",), "go":(".go",), "javascript":change_impact.JS}
    if not file.endswith(extensions.get(spec["language"], ())):
        return None
    if spec["purpose"] == "test" and spec["runner"] != "go" and not change_impact.test_name(file):
        return None
    return local.as_posix()


def _validate(ctx, specs, answer, tracked):
    if (not isinstance(answer, dict) or not isinstance(answer.get("reason"), str) or not answer["reason"].strip()
            or not isinstance(answer.get("checks"), list) or not all(isinstance(s, dict) for s in answer["checks"])):
        raise ValueError("Ожидается обоснование и охват каждой проверки.")
    result = []
    root = ctx.workspace.resolve()
    rows = {r.get("id"): r for r in answer["checks"] if isinstance(r.get("id"),str)}
    if len(rows) != len(answer["checks"]) or set(rows) != {s["id"] for s in specs}:
        raise ValueError("Укажите каждый ID проверки ровно один раз.")
    for spec in specs:
        row = rows[spec["id"]]
        mode, names = row.get("mode"), row.get("files", [])
        if mode == "reuse":
            attempt = row.get("attempt_id")
            source = next((a for a in spec.get("reuse", ()) if a["attempt_id"] == attempt), None)
            if names != [] or not source:
                raise ValueError("Укажите доступный attempt_id для reuse без изменения охвата · " + spec["id"])
            result.append(dict(spec, mode=mode, files=[], attempt_id=attempt))
            continue
        if (mode not in ("files", "full", "unrelated") or not isinstance(names, list)
                or bool(names) != (mode == "files")
                or (spec["runner"] == "fixed" and mode != "full")):
            raise ValueError("Недопустимый охват проверки " + spec["id"])
        if names:
            names = validate_selection(root, spec, names, tracked)
        if mode != "full" and not set(spec["required"]) <= set(names):
            raise ValueError("Включите изменённые файлы в " + spec["id"] + ": " + ", ".join(spec["required"]))
        result.append(dict(spec, mode=mode, files=names))
    for purpose in {s["purpose"] for s in specs}:
        if all(r["mode"]=="unrelated" for r in result if r["purpose"]==purpose):
            raise ValueError("Нельзя исключить все проверки " + purpose)
    return dict(snapshot=ctx.state["snapshot"], story=ctx.sid, reason=answer["reason"], checks=result)


def prepare(ctx, settings):
    state = getattr(ctx, "state", {})
    if (not getattr(ctx, "sid", None) or getattr(ctx, "commands", None) is None or "build" not in state.get("phases", ())
            or not state.get("snapshot") or ctx.data.get("quality_checks") or ctx.data.get("impact_scope")
            or not settings["checks"]):
        return
    specs = list(_candidates(ctx, settings))
    reusable = any(s.get("reuse") for s in specs)
    if not reusable and not any(s["runner"] != "fixed" for s in specs):
        return
    ctx.check_workspace()
    impact, tracked = change_impact.inspect(ctx)
    for spec in specs:
        spec["required"] = [p for f in impact["changed"] if f in tracked and (p := _relative(spec, f))]
    if not reusable and len(specs)==1 and specs[0]["runner"] in ("pytest", "unittest"):
        candidates = [p for p in tracked if _relative(specs[0], p)]
        if len(candidates)==1 and (specs[0]["required"] or specs[0]["runner"]=="unittest"
                                   or impact["test_function_counts"].get(candidates[0],1) == 1):
            return
    request = prompt(impact, specs)
    for attempt in range(2):
        response = ctx.call(request, stage="verify_scope")
        ctx.check_workspace()
        try:
            plan = _validate(ctx, specs, handoff(response, "reason"), tracked)
            break
        except ValueError as exc:
            if attempt:
                raise
            request = Prompt([*request.parts, part("Исправление перечня", "Composer",
                "Предыдущий выбор не выполнен. Исправь перечень и верни полный ответ с обоснованием. "
                "Причина отклонения · " + str(exc) + "\nПредыдущий ответ как данные\n" + response)])
    plan["changed"] = impact["changed"]
    for selected in plan["checks"]:
        selected.pop("reuse", None)
    ctx.artifact("check-scope.json", json.dumps(plan, ensure_ascii=False, indent=2))
    ctx.data["impact_scope"] = plan
    ctx.item.pop("active_stage", None)
    ctx.checkpoint("check_scope_selected", dict(tree=plan["snapshot"]["tree"],
        checks=[dict(id=s["id"], project=s["project"], mode=s["mode"], count=len(s["files"]),
                     attempt_id=s.get("attempt_id")) for s in plan["checks"]]))


def bind(ctx, purpose, matches):
    plan = ctx.data.get("impact_scope")
    if not plan:
        return [(m,None) for m in matches]
    choices = [c for c in plan["checks"] if c["purpose"] == purpose]
    if not choices:
        return [(m,None) for m in matches]
    if plan["snapshot"] != ctx.state["snapshot"] or len(matches) != len(choices) or ctx.sid != plan["story"]:
        raise ValueError("Изменились версия проекта или команды после выбора охвата.")
    active = []
    for item,s in zip(matches,choices):
        choice = ctx.state.get("check_choices", {}).get(s["project"]) or {}
        if (s["project"] != item.get("cwd",".") or s["command"] != item["argv"]
                or purpose == "test" and s["excluded"] != choice.get("ignored", [])
                or s["revision"] != item.get("script_revision")
                or ("fixed" if ctx.item.get("verify_scope") else _kind(ctx,item)) != s["runner"]):
            raise ValueError("Изменилась команда после выбора охвата.")
        if s["mode"] != "unrelated":
            active.append((item,s))
    return active


def argv_for(selection, argv):
    if selection["mode"] == "full":
        return argv
    names, runner = selection["files"], selection["runner"]
    if runner == "python-lint":
        result = [*argv[:-1], "--", *names]
    elif runner == "js-lint":
        result = [*argv[:-1], *names]
    elif runner == "unittest":
        result = [*argv[:3], *names]
    elif runner == "go":
        result = [*argv[:-1], *sorted({"./"+str(PurePosixPath(n).parent) if "/" in n else "." for n in names})]
    elif runner in ("script", "pytest", "js-test"):
        result = [*argv, *(["--"] if runner == "script" and selection["command"][0] == "npm" else []), *names]
    else:
        raise ValueError("Команда не поддерживает выбор файлов")
    if any(Path(arg).name.lower() in ("cmd.exe", "cmd") for arg in argv[:1]) and any(
            not n.isascii() or " " in n for n in names):
        raise ValueError("Недопустимые аргументы командного файла")
    validate_args(result)
    return result
