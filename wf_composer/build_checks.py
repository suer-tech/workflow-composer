"""Advisory Pi Build checks. Verify owns its own measurements and checkpoints."""
import hashlib
from pathlib import Path
import re

from .check_detection import discover
from .check_safety import inspect, redact
from .phase_quality import _check_command, _json, _run


def purposes(config):
    verify = config["phases"]["verify"]
    return tuple(p for p in ("test", "lint") if verify["enabled"] and p in verify["settings"]["checks"])


def _files(folder, paths, purpose, choice):
    if not isinstance(paths, list) or not 1 <= len(paths) <= 25:
        raise ValueError("Select 1–25 Python files.")
    result = []
    for name in paths:
        if not isinstance(name, str) or not re.fullmatch(r"[\w][\w .-]*(?:/[\w][\w .-]*)*\.py", name):
            raise ValueError("Use relative Python filenames with /, without options or node IDs.")
        path = folder / name
        if not path.is_file() or path.resolve() != path or path.stat().st_nlink != 1:
            raise ValueError("Select existing project files without links.")
        if purpose == "test":
            if not (path.name.startswith("test_") or path.name.endswith("_test.py")):
                raise ValueError("Select pytest files.")
            if name in (choice or {}).get("ignored", []):
                raise ValueError("Excluded test file.")
        result.append(name)
    return list(dict.fromkeys(result))


def run_check(ctx, args):
    """Select a known check, never take executable names or command flags from Pi."""
    try:
        if ctx.phase != "build" or "verify" not in ctx.state["phases"] or not isinstance(args, dict):
            raise ValueError("Checks are unavailable.")
        purpose = args.get("purpose")
        if purpose not in purposes(ctx.config) or set(args) - {"purpose", "project", "files"}:
            raise ValueError("Use a configured test or lint check.")
        ctx.check_workspace(binding_only=True)
        language = ctx.config["phases"]["verify"]["settings"]["language"]
        matches = discover(ctx.workspace, purpose, language, ctx.commands)
        if not matches:
            raise ValueError("No matching project check. Registration belongs to Verify.")
        projects = sorted({item.get("cwd", ".") for item in matches})
        if "project" in args:
            matches = [item for item in matches if item.get("cwd", ".") == args["project"]]
        if len(matches) != 1:
            return dict(status="unavailable", projects=projects[:50],
                        error="Select one exact project directory with a single matching check.")
        item = matches[0]
        if item.get("script_revision"):
            key = hashlib.sha256(_json(item).encode()).hexdigest()
            if key not in ctx.state.get("approved_checks", []):
                raise ValueError("The project script requires approval in Verify.")
        relative = item.get("cwd", ".")
        folder = (ctx.workspace / relative).resolve(strict=True)
        if not folder.is_relative_to(ctx.workspace.resolve()):
            raise ValueError("Invalid project directory.")
        choice = ctx.state.get("check_choices", {}).get(relative) if purpose == "test" else None
        if purpose == "test" and item["language"] == "python":
            rows = inspect(ctx.workspace, ctx.config, ctx.commands, ctx.read("plan.md"))
            row = next(row for row in rows if row["purpose"] == purpose and row["cwd"] == relative
                       and row["argv"] == item["argv"])
            if choice or row.get("risks") or row.get("scripts") or row.get("dependencies"):
                if not choice or choice["source"] != row:
                    raise ValueError("The test scope changed or needs approval in Verify.")
        selected = []
        if "files" in args:
            if not item.get("detected") or item["argv"] not in (
                ["python", "-m", "pytest"], ["python", "-m", "ruff", "check", "--no-fix", "."]
            ):
                raise ValueError("File selection requires detected pytest or Ruff.")
            selected = _files(folder, args["files"], purpose, choice)
        _, _, argv, _ = _check_command(ctx, item, purpose)
        if selected:
            if purpose == "lint":
                argv = argv[:-1] + ["--"]
            elif choice and choice["runner"]:
                # An approved project runner may have a different command-line interface.
                # Only send test paths to a runner declaring positional pytest selectors.
                if not _accepts_selectors(Path(argv[1])):
                    raise ValueError("Project runner does not declare test selectors. Omit files.")
            argv.extend(selected)
        result = _run(folder, argv, item.get("timeout", 300))
        output = result["output"] + result["error"]
        code = result["exit_code"]
        empty = purpose == "test" and re.search(r"(?m)^Ran 0 tests? in ", output)
        return dict(status="passed" if code == 0 and not empty else "failed",
                    project=relative, purpose=purpose, files=selected, exit_code=code,
                    output=redact(output)[-6000:], truncated=result["truncated"] or len(output)>6000)
    except (ValueError, RuntimeError, OSError, StopIteration) as exc:
        return dict(status="unavailable", error=redact(str(exc))[-800:] or "Check unavailable.")


def _accepts_selectors(script):
    import ast
    tree = ast.parse(script.read_text("utf-8-sig"))
    return any(isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "add_argument"
               and n.args and getattr(n.args[0], "value", None) == "selectors"
               and any(k.arg == "nargs" and getattr(k.value, "value", None) in ("*", "+") for k in n.keywords)
               for n in ast.walk(tree))
