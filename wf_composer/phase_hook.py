"""Run an isolated Git pre-commit hook to signal review for this story."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile


def _git(workspace, args, **kwargs):
    return subprocess.run(["git", "-C", str(workspace), *args], stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=60, **kwargs)


def pre_commit_signal(ctx):
    """Emit a story-bound signal only after the actual Git hook returned successfully."""
    if not ctx.config["completion"]["auto_commit"]:
        return False
    if "pre_commit_signal" in ctx.data:
        return ctx.data["pre_commit_signal"]
    path = _git(ctx.workspace, ["rev-parse", "--path-format=absolute", "--git-path", "hooks"])
    if path.returncode:
        return False
    original = Path(os.fsdecode(path.stdout).strip())
    payload = {"run_id": ctx.run_id, "story_id": ctx.sid, "attempt_id": ctx.item["id"],
               "nonce": secrets.token_hex(20)}
    with tempfile.TemporaryDirectory(prefix="wf-review-hook-") as directory:
        root = Path(directory)
        marker = root / "signal.json"
        hook = root / "pre-commit"
        # Git for Windows and POSIX both use sh for hooks with this shebang.
        # Paths and data travel in environment variables, never shell source.
        hook.write_bytes(b'#!/bin/sh\nset -eu\n'
                         b'git -c core.hooksPath="$WF_ORIGINAL_HOOKS" hook run --ignore-missing pre-commit\n'
                         b'exec "$WF_HOOK_PYTHON" -I -c \'import os,pathlib; '
                         b'pathlib.Path(os.environ["WF_HOOK_MARKER"]).write_text('
                         b'os.environ["WF_HOOK_PAYLOAD"], encoding="utf-8")\'\n')
        hook.chmod(0o700)
        env = dict(os.environ, WF_HOOK_PYTHON=sys.executable, WF_ORIGINAL_HOOKS=original.as_posix(),
                   WF_HOOK_MARKER=str(marker), WF_HOOK_PAYLOAD=json.dumps(payload, ensure_ascii=True))
        ctx.item["pending_write"] = "pre_commit_hook"
        ctx.checkpoint("pre_commit_started", {"story_id": ctx.sid})
        try:
            result = _git(ctx.workspace, ["-c", "core.hooksPath=" + root.as_posix(),
                                         "hook", "run", "pre-commit"], env=env)
            fired = result.returncode == 0 and marker.is_file() and json.loads(marker.read_text("utf-8")) == payload
            error = result.stderr.decode(errors="replace")[-4096:]
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            fired, error = False, str(exc)
    ctx.data["pre_commit_signal"] = fired
    ctx.item.pop("pending_write", None)
    ctx.checkpoint("pre_commit_hook", {"triggered": fired, "story_id": ctx.sid, "error": error})
    return fired
