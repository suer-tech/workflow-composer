"""One Verify retry on a frozen, tests-only change in a Python subproject."""
from pathlib import Path

from .build_checks import _accepts_selectors, _files
from .check_detection import discover
from .check_safety import validate_args
from .phase_quality import _changed


def select(ctx, request):
    if (ctx.phase != "verify" or ctx.item.get("active_check", "test") != "test" or
            ctx.data.get("quality_checks") or ctx.item.get("result") or
            not isinstance(request, dict) or set(request) != {"project", "files", "tree"}):
        raise ValueError("Select the scope before the first successful Verify check.")
    key = request["project"]
    snapshot = ctx.state.get("snapshot") or {}
    if not snapshot.get("tree") or snapshot["tree"] != request["tree"]:
        raise ValueError("Verify snapshot changed.")
    if not isinstance(key, str) or key == ".":
        raise ValueError("Select a Python subproject.")
    choice = ctx.state.get("check_choices", {}).get(key)
    if not choice or not choice.get("runner"):
        raise ValueError("Select an approved project runner.")
    root = ctx.workspace.resolve()
    folder = root / key
    if not folder.is_relative_to(root) or folder.resolve() != folder:
        raise ValueError("Invalid project path.")
    settings = ctx.config["phases"]["verify"]["settings"]
    checks = discover(root, "test", settings["language"], ctx.commands)
    if not checks or any(not item.get("detected") or item["argv"] != ["python", "-m", "pytest"]
                         for item in checks) or key not in {i["cwd"] for i in checks}:
        raise ValueError("Scope requires auto-detected pytest projects.")
    selected = _files(folder, request["files"], "test", choice)
    validate_args(selected)
    changed = []
    for name in sorted(_changed(root)):
        path = Path(name)
        if path.suffix.lower() == ".md" or path.name == ".gitignore":
            continue
        if not path.is_relative_to(Path(key) / "tests") or path.suffix != ".py":
            if path.is_relative_to(Path(key) / "tests" / "fixtures") and path.suffix in {".json", ".txt"}:
                continue
            raise ValueError("Changes outside the selected tests require full verification.")
        if path.name.startswith("test_") or path.name.endswith("_test.py"):
            if path.relative_to(key).as_posix() not in selected:
                raise ValueError("Include every changed test module.")
        changed.append(name)
    if not changed:
        raise ValueError("No changed Python tests.")
    _files(root, changed, "lint", None)
    if "lint" in settings["checks"]:
        linters = discover(root, "lint", settings["language"], ctx.commands)
        config = folder / "pyproject.toml"
        if (len(linters) != 1 or not linters[0].get("detected") or linters[0]["cwd"] != "."
                or linters[0]["argv"] != ["python", "-m", "ruff", "check", "--no-fix", "."]
                or not config.is_file() or config.resolve() != config):
            raise ValueError("Scope requires detected root Ruff and a project pyproject.toml.")
    return dict(project=key, files=selected, tree=request["tree"], changed=changed,
                excluded_projects=[item["cwd"] for item in checks if item["cwd"] != key])


def scoped_argv(scope, purpose, argv):
    if purpose == "test":
        if len(argv) != 2 or not _accepts_selectors(Path(argv[1])):
            raise ValueError("Approved runner must accept test selectors.")
        return [*argv, *scope["files"]]
    return [*argv[:-1], "--config", scope["project"] + "/pyproject.toml", "--", *scope["changed"]]


def local_check(ctx, purpose, digest):
    """Only operator-installed scripts outside the agent checkout, pinned to this tree."""
    import hashlib
    import os
    from .check_safety import _check_env

    scope = ctx.item.get("verify_scope")
    if (purpose not in {"mutation", "complexity", "coverage"} or not scope or
            scope["tree"] != ctx.state["snapshot"]["tree"] or not isinstance(digest, str)):
        raise ValueError("Expected a local measurement for this Verify snapshot.")
    choice = ctx.state["check_choices"][scope["project"]]
    env = _check_env(ctx.workspace.resolve(), choice["signature"])
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    folder = ctx.engine.store.db_path.parent / "checks" / ctx.run_id / scope["tree"]
    script = folder / (purpose + ".py")
    if (not script.is_file() or script.resolve() != script or script.is_relative_to(ctx.workspace.resolve())
            or script.stat().st_nlink != 1 or not python.is_file() or (python.resolve() != python and os.name == "nt")
            or hashlib.sha256(script.read_bytes()).hexdigest() != digest):
        raise ValueError("Invalid local measurement or changed script.")
    return {"language": "python", "purpose": purpose, "argv": [str(python), "-I", "-X", "utf8", "-B", str(script)],
            "sha256": digest}


def retry_measurement(ctx, replacements):
    """Recover a failed measurement only on the exact previously verified files."""
    from .phase_quality import _check_key, _measurements

    state = ctx.state
    previous = state["results"][-1]
    pending = previous.get("phase") == "build" and previous.get("outcome") == "pending"
    if pending:
        if previous.get("attempt_id") != ctx.item.get("id"):
            raise ValueError("Unexpected pending Build.")
        previous = state["results"][-2]
    if (ctx.phase != "build" or ctx.item.get("return_from") != "verify" or ctx.item.get("pending_write")
            or previous["phase"] != "verify" or previous["story_id"] != ctx.sid
            or not previous.get("snapshot") or not previous["result"].get("defect")
            or not isinstance(replacements, dict) or not replacements):
        raise ValueError("Expected a failed Verify measurement before this correction.")
    checks = previous["result"]["checks"]
    failed = [check for check in checks if check["exit_code"] != 0]
    if (set(replacements) != {check["purpose"] for check in failed} or any(
            not check.get("sha256") or check["sha256"] == replacements[check["purpose"]]
            or (any(_measurements(check["output"])) and not (
                check["purpose"] == "coverage" and "Traceback (most recent call last):" in check["output"]
                and "UnicodeEncodeError:" in check["output"].strip().splitlines()[-1]))
            for check in failed)):
        raise ValueError("Only failed local commands without usable measurements can be replaced.")
    if ctx.item.get("entered"):
        from .git_ops import check_run_workspace
        actual = check_run_workspace(ctx.engine.store, ctx.task["id"], ctx.run_id, ctx.workspace, snapshot=True)
        if actual != previous["snapshot"] or not ctx.item.get("revision_paths"):
            raise ValueError("The previous Verify snapshot is required.")
        if pending:
            from .attempts import decide_output
            decide_output(ctx, "rejected", "Повтор измерения на прежнем снимке без изменения проекта.")
        state["artifacts"][ctx.sid].update(ctx.item["revision_paths"])
        state["snapshot"] = actual
    if state.get("snapshot") != previous["snapshot"]:
        raise ValueError("Verify snapshot changed.")
    sid = ctx.sid
    following = state["queue"][1]
    if following["phase"] != "verify" or following["story_id"] != sid or following.get("entered"):
        raise ValueError("Verify is not queued.")
    scope = next((check["scope"] for check in checks if check.get("scope")), None)
    digests = {check["purpose"]: check["sha256"] for check in checks if check.get("sha256")}
    digests.update(replacements)
    ctx.item = following
    following.update(verify_scope=scope, local_checks=digests)
    # Older queues copied a failed measurement into every subsequent review.
    for step in state["queue"][1:]:
        if step.get("story_id") != sid or step["phase"] not in ("verify", "review"):
            break
        if step.get("feedback") == previous["result"].get("feedback"):
            step.pop("feedback", None)
    for purpose, digest in digests.items():
        local_check(ctx, purpose, digest)
    cache = {}
    for check in checks:
        if check["exit_code"] == 0:
            key = _check_key(check["purpose"], check.get("language", "python"),
                             check["argv"], check.get("cwd", "."), check.get("sha256"))
            cache[key] = check
    following["data"] = {"quality_checks": cache}
    state["queue"].pop(0)
    state["counts"][sid] += 1


def prepare_verification(ctx, args):
    """Pin checks before the first Verify command, including after a Build correction."""
    step = ctx.item
    if step.get("entered") or ctx.phase != "verify":
        raise ValueError("Select a pending Verify step.")
    step["verify_scope"] = select(ctx, args["verify_scope"])
    checks = args.get("local_checks", {})
    if not isinstance(checks, dict):
        raise ValueError("Expected local measurement hashes.")
    for purpose, digest in checks.items():
        local_check(ctx, purpose, digest)
    step["local_checks"] = checks
