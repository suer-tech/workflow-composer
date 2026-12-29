"""Verify command diagnostics and run-scoped recovery for failed measurements."""
import ast
from pathlib import Path
import shutil
import sys

from .check_safety import environment, validate_args
from . import comparison_mutation


MEASURES = ("mutation", "coverage", "complexity")
MUTATION_COUNTS = ("mutants_killed", "mutants_survived", "killed", "survived",
                   "mutations_killed", "mutations_survived")


def _executables(argv):
    yield argv[0]
    # Inspect literal subprocess argv without executing the proposed Python.
    executable = Path(argv[0]).name.lower().removesuffix(".exe")
    version = executable.removeprefix("python")
    if version == executable or "-c" not in argv:
        return
    if version and (version.count(".") > 1 or not all(v.isdecimal() for v in version.split("."))):
        return
    try:
        tree = ast.parse(argv[argv.index("-c")+1])
    except (SyntaxError, IndexError, RecursionError):
        return
    for stmt in tree.body:
        call = getattr(stmt, "value", None)
        if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name) and call.func.value.id == "subprocess"
                and call.func.attr in {"run", "call", "Popen", "check_call", "check_output"} and call.args
                and isinstance(call.args[0], (ast.List, ast.Tuple)) and call.args[0].elts):
            first = call.args[0].elts[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                yield first.value


def missing_tool(workspace, argv):
    validate_args(argv)
    for program in _executables(argv):
        path = Path(program)
        if path.is_absolute() or path.name != program:
            program = str(workspace / path)
        if not shutil.which(program, path=environment(workspace).get("PATH")):
            return path.name or program
    return None


def unavailable(name):
    return f"Не найдена программа «{name}». Установите её в окружение Composer или замените команду проверки."


def fail(ctx, item, description, detail=""):
    if getattr(ctx, "phase", None) == "verify":
        ctx.item["measurement_failure"] = dict(purpose=item["purpose"], language=item["language"],
            argv=item["argv"], reason=description, diagnostic=detail[-1600:])
    raise ValueError(description)


def offer(state, decision):
    """Include paused runs written before structured diagnostics existed."""
    step = state["queue"][0]
    purpose = step.get("active_check")
    if (step["phase"] != "verify" or purpose not in MEASURES or step.get("pending_write")
            or "retry" not in decision["actions"] or step.get("result") or step.get("local_checks", {}).get(purpose)):
        return decision
    failure = step.get("measurement_failure")
    if not failure:
        if not decision["prompt"].startswith(("Ошибка измерителя " + purpose + ".",
                                               "No machine-readable measurements for " + purpose + ".")):
            return decision
        candidates = [c for c in state["commands"] if c["purpose"] == purpose]
        if len(candidates) != 1:
            return decision
        failure = dict(candidates[0], reason="Измеритель не вернул корректный результат.",
                       diagnostic=decision["prompt"][-1600:])
    if failure["purpose"] != purpose:
        return decision
    workspace = Path(state["task"].get("worktree") or state["project_root"])
    try:
        missing = missing_tool(workspace, failure["argv"])
    except (OSError, ValueError):
        return decision
    actions = list(decision["actions"])
    actions.insert(1, "replace_measurement")
    if purpose == "mutation" and failure["language"] in ("python", "auto"):
        try:
            comparison_mutation.sources(workspace.resolve())
        except (OSError, ValueError):
            pass
        else:
            actions.insert(1, "compare_mutations")
    cached = [c["purpose"] for c in step.get("data", {}).get("quality_checks", {}).values()
              if c.get("exit_code") == 0]
    info = dict(decision["details"], measurement=failure, completed_checks=cached)
    reason = failure["reason"]
    if reason.startswith("No machine-readable"):
        reason = "Команда не вернула корректные числовые показатели в JSON."
        if purpose == "mutation":
            reason += " Нужны счётчики mutants_killed и mutants_survived. Нулевое число мутаций не считается проверкой."
    return dict(decision, actions=actions, details=info, prompt=f"Verify · {purpose}. " +
                (unavailable(missing) if missing else reason))


def replace(ctx, decision, action, args):
    args = dict(args)
    save = args.pop("save_after_success", False)
    if type(save) is not bool:
        raise ValueError("Укажите, сохранять ли команду после проверки.")
    failure = decision["details"]["measurement"]
    purpose, language = failure["purpose"], failure["language"]
    if action == "compare_mutations":
        if args or purpose != "mutation":
            raise ValueError("Ожидался встроенный профиль сравнений.")
        comparison_mutation.sources(ctx.workspace.resolve())
        argv = [sys.executable, "-I", "-B", "-X", "utf8", str(Path(comparison_mutation.__file__).resolve())]
    else:
        if set(args) != {"argv"}:
            raise ValueError("Укажите команду массивом аргументов.")
        argv = args["argv"]
    missing = missing_tool(ctx.workspace, argv)
    if missing:
        raise ValueError(unavailable(missing))
    if argv == failure["argv"]:
        raise ValueError("Для той же команды выберите повтор.")
    ctx.check_phase_workspace()
    matches = [c for c in ctx.commands if c["purpose"] == purpose and c["language"] == language]
    if len(matches) > 1 or (matches and matches[0]["argv"] != failure["argv"]):
        raise ValueError("Команда уже изменилась. Обновите страницу.")
    if not matches:
        matches.append(dict(purpose=purpose, language=language))
        ctx.commands.append(matches[0])
    command = matches[0]
    command["argv"] = argv
    command.pop("save_after_measurement", None)
    original = command.pop("replace_project_argv", failure["argv"])
    if save:
        command.update(save_after_measurement=True, replace_project_argv=original)
    ctx.item.pop("measurement_failure", None)
    ctx.item.pop("bad_call", None)
