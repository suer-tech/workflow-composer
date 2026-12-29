"""Tie OCR test evidence to Composer's actual proposed git tree, including untracked files."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .git_ops import _line, _names


def _changes(ctx, folder):
    snap=ctx.state["snapshot"]
    root=folder.relative_to(ctx.workspace).as_posix()
    args=(snap["head"],snap["tree"],"--",root+"/src")
    changes, former = {}, {}
    selection = getattr(ctx, "data", {}).get("impact_scope")
    affected = set(selection["changed"]) if selection and selection["snapshot"] == snap else None
    for name in _names(ctx.workspace,"diff","--no-renames","--name-only","--diff-filter=AMDT","-z",*args):
        if affected is not None and name not in affected:
            continue
        if not name.endswith(".py") or not name.startswith(root+"/src/"):
            continue
        patch=_line(ctx.workspace,"diff","--no-renames","--no-color","--no-ext-diff","-U0",*args[:2],"--",name)
        path = name[len(root)+1:]
        changed = []
        for line in patch.splitlines():
            if line.startswith("@@ -"):
                old, sep, size = line.split()[1].removeprefix("-").partition(",")
                length = int(size) if sep else 1
                if length:
                    former.setdefault(path, []).append([int(old), length])
                # Unified diff hunk headers have a new-file range +start[,count].
                start, sep, count = line.split()[2].removeprefix("+").partition(",")
                changed.extend(range(int(start), int(start) + (int(count) if sep else 1)))
        if changed:
            changes[path] = changed
    return changes, former


def changed_lines(ctx, folder):
    return _changes(ctx, folder)[0]


def execute(ctx,folder,argv,run,timeout):
    if argv[1:3]!=["-m","pytest"]:
        raise ValueError("Профиль OCR требует изолированный pytest для каталога Verify")
    snap=ctx.state["snapshot"]
    current = getattr(ctx, "data", {}).get("branch_map")
    spec = {"base": snap["head"], "tree": snap["tree"],
            "command": argv, "excluded": [x[9:] for x in argv if x.startswith("--ignore=")]}
    if current:
        spec["changed"], spec["base_ranges"] = _changes(ctx, folder)
        spec["map_sha256"] = current["sha256"]
    else:
        spec["changed"] = changed_lines(ctx, folder)
    with TemporaryDirectory() as temp:
        path=Path(temp)/"branch-report.json"
        path.with_suffix(".input").write_text(json.dumps(spec),encoding="utf8")
        command=[argv[0],"-I",str(Path(__file__).with_name("ocr_proof_runner.py")),str(path),*argv[3:]]
        result=run(folder,command,timeout)
        code = result["exit_code"]
        if code not in (0, 1) or not path.is_file():
            reason = f"Код завершения процесса {code}." if code is not None else "Процесс не завершён."
            return dict(result, measurement_warning=reason + " Нет отчёта о ветвях. Проверь журнал команды.")
        try:
            data = json.loads(path.read_bytes())
        except (ValueError, OSError):
            return dict(result, measurement_warning="Не удалось прочитать branch-report.json. Проверь журнал команды.")
        if (not isinstance(data, dict) or not spec.items() <= data.items()
                or data.get("pytest_exit") != code):
            return dict(result, measurement_warning="Отчёт OCR не соответствует входным данным или коду завершения.")
        return dict(result, branch_report=data)


def validate(proof, snapshot):
    """Supply a proof warning to Verify and Review without deciding the next step."""
    if (not isinstance(proof, dict) or not snapshot or proof.get("base") != snapshot["head"]
            or proof.get("tree") != snapshot["tree"] or not proof.get("command")
            or proof.get("pytest_exit") not in (0, 1)
            or not all(isinstance(proof.get(k), list) for k in ("passed", "evidence", "missing", "excluded", "skipped"))
            or not isinstance(proof.get("changed"), dict)):
        raise ValueError("Отсутствуют актуальные замеры pytest для текущей базы и дерева. Проверь журнал Verify.")
    # Older successful reports have no separate failed/not_run lists.
    failed = proof.get("failed", [])
    not_run = proof.get("not_run", [])
    passed = set(proof["passed"]).difference(failed, proof["skipped"], not_run, proof.get("xpassed", []))
    confirmed = sum(any(t in passed for t in entry["tests"]) for entry in proof["evidence"])
    total = len(proof["evidence"])
    if (proof["pytest_exit"] or failed or not_run or proof.get("collection_errors") or not passed
            or not proof.get("ok") or proof["missing"] or confirmed != total):
        status = "Частичные данные Verify." if passed else "Нет пройденных тестов для подтверждения ветвей."
        raise ValueError(
            f"{status} pytest завершился с кодом {proof['pytest_exit']}. "
            f"Прошли {len(passed)}, упали {len(failed)}, пропущены {len(proof['skipped'])}, не запущены {len(not_run)}. "
            f"Пройденные тесты подтвердили {confirmed} из {total} проверяемых переходов. "
            "Оцени сбои и недостающие доказательства отдельно."
        )
