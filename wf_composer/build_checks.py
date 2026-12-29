"""Advisory Build and reviewer checks. Verify owns its own measurements and checkpoints."""
import hashlib
from pathlib import Path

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
        if not isinstance(name, str) or not name.endswith(".py") or any(
            not segment or not (segment[0].isalnum() or segment[0] == "_")
            or any(not (c.isalnum() or c in "_ .-") for c in segment)
            for segment in name.split("/")
        ):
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


def reviewer_check(ctx, args, *, emit=None):
    from .review_tools import QUALITY
    if ctx.phase not in QUALITY or "build" not in ctx.state["phases"]:
        return dict(status="unavailable", error="No isolated Build workspace.")
    ctx.check_workspace()
    result = run_check(ctx, args, reviewing=True, emit=emit)
    ctx.check_workspace()
    return result


def _attempt(ctx, item, project, files, reviewing):
    # Bind an installation to the failed check, not just to a package name.
    # The interpreter path may change when a fresh isolated env is prepared.
    key = hashlib.sha256(_json([ctx.phase, reviewing, project, item["purpose"], item["argv"], files]).encode()).hexdigest()
    data = getattr(ctx, "data", ctx.state)
    return data.setdefault("advisory_recovery", {}).setdefault(key, {"failed":False, "attempts":0})


def _install(ctx, item, project, attempt, proposal, emit, *, new=False):
    if not attempt or not (attempt["failed"] or new):
        raise ValueError("A failed check with the same project, purpose and files is required.")
    if not new and attempt["attempts"] >= 2:
        raise ValueError("Recovery attempts exhausted for this check.")
    if (not isinstance(proposal, dict) or set(proposal) != {"package", "source", "reason"}
            or not all(isinstance(s, str) and s.strip() and "\0" not in s for s in proposal.values())):
        raise ValueError("install_dependency requires package, source and reason.")
    from .dependency_install import install_dependency
    from .environment_setup import ensure_choice
    if not new:
        attempt["attempts"] += 1
    def report(status):
        if emit:
            emit("agent_message", dict(tool="install_dependency", status=status, project=project,
                 purpose=item["purpose"], attempt=attempt["attempts"],
                 text="install_dependency · " + status, **{k:redact(v) for k,v in proposal.items()}))
    report("installing")
    try:
        choice = ensure_choice(ctx, item, _run)
        installation = install_dependency(ctx, item, choice, proposal, _run, **({"allow_new":True} if new else {}))
    except (ValueError, RuntimeError, OSError):
        report("failed")
        raise
    report(installation["status"])
    if installation["status"] == "installed":
        from .environment_setup import record_installation
        record_installation(ctx, project, proposal, installation)
        report("retrying")
    return installation, report


def run_check(ctx, args, *, reviewing=False, emit=None):
    """Select a known check, never take executable names or command flags from Pi."""
    try:
        if (ctx.phase not in ("test_first", "build") and not reviewing) or "verify" not in ctx.state["phases"] or not isinstance(args, dict):
            raise ValueError("Checks are unavailable.")
        purpose = args.get("purpose")
        if purpose not in purposes(ctx.config) or set(args) - {"purpose", "project", "files", "install_dependency"}:
            raise ValueError("Use a configured test or lint check.")
        ctx.check_workspace(binding_only=True)
        settings = ctx.config["phases"]["verify"]["settings"]
        matches = discover(ctx.workspace, purpose, settings["language"], ctx.commands, directory=settings.get("directory"),preferences=settings)
        if not matches:
            raise ValueError("No matching project check. Registration belongs to Verify.")
        projects = sorted({item.get("cwd", ".") for item in matches})
        if "project" in args:
            matches = [item for item in matches if item.get("cwd", ".") == args["project"]]
        if len(matches) != 1:
            return dict(status="unavailable", projects=projects[:50],
                        error="Select one exact project directory with a single matching check.")
        item = matches[0]
        script_pending = (item.get("script_revision") and
                          hashlib.sha256(_json(item).encode()).hexdigest() not in ctx.state.get("approved_checks", []))
        relative = item.get("cwd", ".")
        folder = (ctx.workspace / relative).resolve(strict=True)
        if not folder.is_relative_to(ctx.workspace.resolve()):
            raise ValueError("Invalid project directory.")
        new = False
        if not reviewing and ctx.phase == "build" and "install_dependency" in args:
            from .dependency_install import new_declaration
            new = new_declaration(ctx, item, args["install_dependency"])
        if script_pending and not (new and item.get("language") == "javascript"):
            raise ValueError("The project script requires approval in Verify.")
        choice = ctx.state.get("check_choices", {}).get(relative) if purpose == "test" else None
        addition = None
        if purpose == "test" and item["language"] == "python":
            rows = inspect(ctx.workspace, ctx.config, ctx.commands, ctx.read("plan.md"))
            row = next(row for row in rows if row["purpose"] == purpose and row["cwd"] == relative
                       and row["argv"] == item["argv"])
            if choice or row.get("risks") or row.get("scripts") or row.get("dependencies"):
                if not choice or choice["source"] != row:
                    if not new:
                        raise ValueError("The test scope changed or needs approval in Verify.")
                    from .environment_setup import addition_profile
                    choice, addition = addition_profile(ctx, item, row, rows, args["install_dependency"], _run)
        selected = []
        if "files" in args:
            from .impact_scope import specification, validate_selection, argv_for
            spec = specification(ctx, item, "advisory")
            if spec["runner"] == "fixed":
                raise ValueError("The configured check has no verified file selection interface.")
            selected = validate_selection(ctx.workspace.resolve(), spec, args["files"])
        attempt = None
        if (item.get("language") == "javascript" or
                (item.get("language") == "python" and item["argv"][:2] == ["python", "-m"]
                 and not (ctx.state.get("check_choices", {}).get(relative) or {}).get("runner"))):
            attempt = _attempt(ctx, item, relative, selected, reviewing)
        installation = None
        if attempt and reviewing and ctx.phase == "verify" and not selected:
            # Use this attempt's saved failure. Never rerun a full suite just to
            # unlock installation of an already diagnosed missing dependency.
            for record in getattr(ctx,"data",{}).get("quality_checks",{}).values():
                if (record.get("purpose") == purpose and record.get("cwd",".") == relative
                        and record.get("exit_code") != 0 and not record.get("scope")):
                    attempt["failed"] = True
        if "install_dependency" in args:
            installation, report = _install(ctx, item, relative, attempt, args["install_dependency"], emit, new=new)
            if installation["status"] != "installed":
                return dict(status="unavailable", project=relative, purpose=purpose, files=selected,
                            installation=installation, error=redact(installation.get("output") or "Installation unavailable."))
            if script_pending:
                return dict(status="unavailable", project=relative, purpose=purpose, files=selected,
                            installation=installation, error="Installed. Running this project script requires approval in Verify.")
            if addition:
                choice.update(source=row, approved_inspection=rows, adopted_addition=True)
                ctx.state["check_declarations"][relative] = addition
        _, _, argv, _ = _check_command(ctx, item, purpose)
        if selected:
            argv = argv_for(dict(spec,mode="files",files=selected), argv)
        advisory = (purpose == "test" and ctx.state.get("factory", {}).get("ocr_proof")
                    and item["language"] == "python" and choice and not choice["runner"]
                    and argv[1:3] == ["-m", "pytest"])
        if advisory:
            runner = Path(__file__).with_name("ocr_proof_runner.py")
            argv = [argv[0], "-I", "-B", str(runner), "--advisory", *argv[3:]]
        result = _run(folder, argv, item.get("timeout", 1200 if advisory else 300))
        output = redact(result["output"] + result["error"])
        code = result["exit_code"]
        response = dict(status="passed" if code == 0 else "failed",
                        project=relative, purpose=purpose, files=selected, exit_code=code,
                        output=output, truncated=result["truncated"])
        if attempt is not None:
            attempt["failed"] = code != 0
            if attempt["failed"]:
                response["recovery_attempts_left"] = 2 - attempt["attempts"]
        if installation:
            response["installation"] = installation
            report(response["status"])
        return response
    except (ValueError, RuntimeError, OSError, StopIteration) as exc:
        return dict(status="unavailable", error=redact(str(exc)) or "Check unavailable.")


def _accepts_selectors(script):
    import ast
    tree = ast.parse(script.read_text("utf-8-sig"))
    return any(isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "add_argument"
               and n.args and getattr(n.args[0], "value", None) == "selectors"
               and any(k.arg == "nargs" and getattr(k.value, "value", None) in ("*", "+") for k in n.keywords)
               for n in ast.walk(tree))
