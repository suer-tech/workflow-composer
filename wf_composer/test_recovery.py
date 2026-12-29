"""Recovery checkpoints for interrupted Pi calls, including partial Python tests."""
import ast
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from .engine_storage import dump
from .model_context import Prompt, part


def offer(state, db):
    """Make inspection available to existing paused runs without replaying a write."""
    d = state.get("decision")
    if not d or not state.get("queue"):
        return d
    if d["kind"] == "check_scope" and state.get("factory"):
        from .factory_route import legacy_offer
        return legacy_offer(state, db, d)
    step = state["queue"][0]
    if (d["kind"] == "ocr_decision" and step["phase"] == "enrich"
            and step.get("data", {}).get("ocr_gate", {}).get("accepted")
            and step["data"].get("ocr_report") and step["data"].get("ocr_limits")):
        return {**d, "actions": [*d["actions"], "recheck_ocr"]}
    if state.get("answer_key") == "recovery" and d["kind"] == "operation_failed" and step["phase"] == "verify":
        from .measurement_recovery import offer as measurement_offer
        return measurement_offer(state, d)
    if (state.get("answer_key") == "recovery" and d["kind"] == "operation_failed"
            and step["phase"] == "test_first" and step.get("active_stage") == "tests"
            and step.get("pending_write") and "before_tests" in step.get("data", {})
            and "test_paths.md" in state.get("artifacts", {}).get(step["story_id"] or "", {})):
        return {**d, "actions": ["inspect_tests", "stop"]}
    if (state.get("answer_key") == "recovery" and d["kind"] == "operation_failed"
            and step["phase"] == "build" and step.get("active_stage") in ("build","build_recovery","revision")
            and step.get("pending_write") and "before_build" in step.get("data", {})):
        event = db.execute("""SELECT json_extract(e.payload,'$.request.pi.diagnostics')
               FROM events e JOIN calls c ON c.run_id=e.run_id AND c.call_id=json_extract(e.payload,'$.call_id')
               WHERE e.kind='call_started' AND c.call_id=? AND c.attempt_id=? AND c.status='failed'""",
               (step["pending_write"],step["id"])).fetchone()
        if event and any(x.get("kind") in ("timeout","length","context") for x in json.loads(event[0] or "[]")):
            return {**d,"actions":["inspect_build","stop"]}
    return d


def _safe(root, name):
    path = root / name
    if (not name or Path(name).drive or not path.is_relative_to(root) or path.resolve() != path
            or not path.is_file() or path.stat().st_nlink != 1 or ":" in name):
        raise ValueError("Недоступен безопасный путь к файлу проверки.")
    return path


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def written_files(ctx, db):
    call = ctx.item["pending_write"]
    record = db.execute("""SELECT status,model FROM calls WHERE run_id=? AND call_id=?
        AND attempt_id=? AND phase=? AND role='executor'""",
        (ctx.run_id, call, ctx.item["id"],ctx.phase)).fetchone()
    if not record or record["status"] != "failed" or not (record["model"] or "").startswith("pi/"):
        raise ValueError("Восстановление возможно только для завершённого с ошибкой вызова Pi.")
    paths, active = set(), {}
    for event in db.execute("""SELECT payload FROM events WHERE run_id=? AND kind='agent_message'
            AND json_extract(payload,'$.call_id')=? ORDER BY id""", (ctx.run_id, call)):
        payload = json.loads(event[0])
        if payload.get("text") not in ("Pi · write", "Pi · edit"):
            continue
        name = (payload.get("file") or "").replace("\\", "/")
        if not name or ".." in name.split("/") or Path(name).is_absolute():
            raise ValueError("Не удалось сверить путь записи Pi.")
        if ctx.phase == "test_first" and "tests" not in name.split("/")[:-1]:
            raise ValueError("Вызов изменял файлы вне каталога tests. Нужна ручная проверка.")
        key = name, payload["text"]
        active[key] = active.get(key,0) + (1 if payload.get("duration") is None else -1)
        if active[key] < 0:
            raise ValueError("Неполный журнал записи.")
        paths.add(name)
    if not paths or any(active.values()):
        raise ValueError("Нет подтверждения завершения записи. Проверьте рабочую копию.")
    if "build" not in ctx.state["phases"]:
        raise ValueError("Для восстановления необходимо привязанное рабочее дерево Git.")
    return paths


def inspect_build(ctx, db, automatic=False):
    from .phase_quality import _changed
    paths = written_files(ctx, db)
    before = ctx.data["before_build"]
    after = _changed(ctx.workspace)
    changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
    prior = set(ctx.item.get("build_recovery", {}).get("files", {}))
    if automatic and changed - paths - prior:
        raise ValueError("Появились изменения вне журнала Pi. Проверьте состав файлов.")
    if not changed or paths - set(after):
        raise ValueError("Записанные файлы не совпадают с составом поставки Git.")
    hashes = {}
    for name in sorted(changed | paths):
        data = _safe(ctx.workspace, name).read_bytes()
        if name.endswith(".py"):
            compile(data, name, "exec")
        elif name.endswith(".json"):
            json.loads(data)
        hashes[name] = _digest(data)
    ctx.check_workspace(capture=True)
    return dict(call_id=ctx.item["pending_write"], files=hashes, snapshot=ctx.state["snapshot"],
                note=ctx.item.get("build_recovery",{}).get("note",""), unlogged=sorted(changed - paths - prior))


def resume_interrupted(ctx, db, reason):
    step = ctx.item
    if reason == "context" and not step.get("pending_write"):
        return False
    count = step.get(reason + "_resumes", 0)
    if count >= 2 or step.get("browser_actions") or step.get("active_stage") == "command":
        return False
    if step.get("pending_write"):
        if step["phase"] == "test_first" and step.get("active_stage") == "tests":
            plan = inspect_tests(ctx, db)
            from .phase_quality import _changed
            baseline = ctx.data.get("before_test_files", {})
            after = _changed(ctx.workspace)
            changed = {p for p in baseline.keys() | after.keys() if baseline.get(p) != after.get(p)}
            if changed - set(plan["files"]) or set(plan["files"]) - set(after):
                raise ValueError("Проверьте изменения вне журнала тестов.")
            step["test_recovery"] = plan
        elif step["phase"] == "build" and step.get("active_stage") in ("build","build_recovery","revision"):
            if ctx.config["phases"]["build"]["settings"]["browser_tool"]:
                return False
            step["build_recovery"] = inspect_build(ctx, db, automatic=True)
        else:
            return False
        step.pop("pending_write")
    step[reason + "_resumes"] = count + 1
    step["fresh_after_" + reason] = True
    return True


def _test_selectors(graph):
    """Read pytest node IDs embedded in Mermaid labels without interpreting surrounding prose."""
    fragments = graph.split("::")
    for left, right in zip(fragments, fragments[1:]):
        if not right.startswith("test_") or not left.endswith(".py"):
            continue
        start = len(left)
        while start and (left[start - 1].isalnum() or left[start - 1] in "_./-"):
            start -= 1
        path = left[start:]
        if "tests" not in path.split("/") or path.startswith("/"):
            continue
        end = 5
        while end < len(right) and (right[end].isalnum() or right[end] == "_"):
            end += 1
        if end > 5:
            yield path, right[:end]


def inspect_tests(ctx, db):
    call = ctx.item["pending_write"]
    paths = written_files(ctx, db)
    ctx.check_workspace(capture=True)
    base = ctx.state["snapshot"]["head"]
    base_tree = subprocess.check_output(["git","rev-parse",base+"^{tree}"], cwd=ctx.workspace,
                                        text=True, timeout=10).strip()
    graph = ctx.read("test_paths.md")
    hashes, functions = {}, {}
    for name in sorted(paths):
        data = _safe(ctx.workspace, name).read_bytes()
        hashes[name] = _digest(data)
        if name.endswith(".py"):
            tree = ast.parse(data, filename=name)
            compile(tree, name, "exec")
            functions[name] = {node.name for node in tree.body
                               if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    selectors = list(_test_selectors(graph))
    if not selectors:
        raise ValueError("В графе нет точных пар tests/файл.py::test_имя.")
    missing, total = [], set()
    roots = {p.split("tests/")[0] for p in functions}
    for suffix, fn in selectors:
        if ".." in suffix.split("/"):
            raise ValueError("Недопустимый путь в схеме тестов.")
        candidates = [p for p in functions if p == suffix or p.endswith("/" + suffix)]
        if not candidates:
            # The graph may explicitly cite unchanged tests as existing evidence.
            found = {prefix + suffix for prefix in roots | {""} if (ctx.workspace / (prefix + suffix)).is_file()}
            if len(found) == 1:
                source = _safe(ctx.workspace, found.pop()).read_bytes()
                if any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn
                       for n in ast.parse(source).body):
                    continue
        if len(candidates) != 1:
            raise ValueError("Нет однозначного изменённого файла для " + suffix)
        name = candidates[0]
        if (name, fn) in total:
            continue
        total.add((name, fn))
        if fn not in functions[name]:
            missing.append({"path": name, "name": fn})
    if not total:
        raise ValueError("В изменённых файлах не найдено селекторов из графа.")
    return dict(call_id=call, files=hashes, graph=_digest(graph.encode()), missing=missing, base_tree=base_tree,
                total=len(total), snapshot=ctx.state.get("snapshot"))


def _additions(response, missing):
    from .text_formats import json_body
    items = json.loads(json_body(response))
    if not isinstance(items, list) or len(items) != len(missing):
        raise ValueError("Ожидался JSON-массив только с недостающими тестами.")
    additions = {}
    for target, code in zip(missing, items):
        if not isinstance(code, str):
            raise ValueError("Ожидался исходный код функции.")
        tree = ast.parse(code)
        if (len(tree.body) != 1 or not isinstance(tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef))
                or tree.body[0].name != target["name"]
                or not any(isinstance(n, ast.Assert) for n in ast.walk(tree))):
            raise ValueError("Ожидалась одна тестовая функция с assert: " + target["name"])
        additions.setdefault(target["path"], bytearray()).extend(("\n\n" + code.strip() + "\n").encode())
    return additions


def complete_tests(ctx, graph):
    plan = ctx.item["test_recovery"]
    if _digest(graph.encode()) != plan["graph"]:
        raise ValueError("Схема проверок изменилась после согласования.")
    missing = plan["missing"]
    additions = {}
    if missing:
        instructions = (
            "Recovery of a partially written Test-First attempt. Existing tests must remain byte-for-byte intact. "
            "Return ONLY a JSON array of Python source strings in the listed order, one function per string, "
            "with exactly the requested name and at least one meaningful assert. No surrounding markdown. "
            "Only these missing cases. Read the existing modules, fixtures and relevant production logic. "
            "Use existing fixtures, local imports and nested helpers only. Do not write files, change implementation, "
            "skip cases or claim tests ran. Prefer deterministic offline checks. The host appends validated code. "
            "For Git identity use the supplied HEAD and tree of the original base. Do not assert the working tree is clean.\n"
            + dump(missing) + "\nBase commit: " + plan["snapshot"]["head"] + " tree: " + plan["base_tree"])
        request = Prompt([part("Восстановление тестов", "Test-First", instructions),
                          part("test_paths.md", "Test-First", graph, "\n", "test_paths.md")])
        answer = ctx.call(request, stage="test_recovery")
        additions = _additions(answer, missing)

    # Validate the complete set before replacing anything. A retry can only
    # encounter the exact original bytes or the exact already-applied result.
    writes = {}
    for name, digest in plan["files"].items():
        path = _safe(ctx.workspace, name)
        data = path.read_bytes()
        extra = additions.get(name)
        if _digest(data) != digest:
            if extra and data.endswith(extra) and _digest(data[:-len(extra)]) == digest:
                continue
            raise ValueError("Файл изменился после проверки: " + name)
        if extra:
            compile(data + extra, name, "exec")
            writes[name] = data + extra
    if writes:
        # A retry after a filesystem error must retain this validated response.
        ctx.item.pop("bad_call", None)
        ctx.checkpoint()
        ctx.engine.before_operation(ctx)
        for name, data in writes.items():
            ctx.check_workspace()
            path = _safe(ctx.workspace, name)
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
                temp = Path(file.name)
                file.write(data)
            try:
                if _digest(_safe(ctx.workspace, name).read_bytes()) != plan["files"][name]:
                    raise ValueError("Файл изменился во время восстановления: " + name)
                temp.chmod(path.stat().st_mode)
                os.replace(temp, path)
            finally:
                temp.unlink(missing_ok=True)
            ctx.check_workspace(capture=True)
            ctx.checkpoint("test_file_restored", {"path": name})
        ctx.checkpoint("tests_restored", {"call_id": plan["call_id"], "added": len(missing)})
    return (f"Test-First: сохранено {plan['total']-len(missing)} функций, "
            f"добавлено {len(missing)}. Выполнение проверяет Verify.\n" +
            "\n".join(f"- {m['path']}::{m['name']}" for m in missing))
