"""Run one Codex turn in a caller-selected project worktree."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
from uuid import UUID


def _decode(data):
    return data.decode("utf-8", errors="replace")


def _parse(stdout, stderr, returncode, previous_session, failure=None, previous_usage=None):
    counts = dict.fromkeys(("input_tokens", "cached_input_tokens", "output_tokens"))
    session = previous_session
    message = ""
    model = None
    completed = False
    errors = []
    notices = []
    for line in stdout.splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                raise ValueError
        except ValueError:
            errors.append("Invalid Codex JSONL record")
            continue
        kind = event["type"]
        if kind in ("thread.started", "turn.started", "turn.completed"):
            emitted_model = event.get("model")
            if isinstance(emitted_model, str) and emitted_model.strip():
                model = emitted_model.strip()
        if kind == "thread.started":
            emitted = event.get("thread_id")
            if not isinstance(emitted, str) or not emitted or (session and emitted != session):
                errors.append("Unexpected Codex thread ID")
            else:
                session = emitted
        elif kind == "item.completed":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message":
                message = item.get("text") or ""
        elif kind == "turn.completed":
            completed = True
            usage = event.get("usage")
            if isinstance(usage, dict):
                for key in counts:
                    value = usage.get(key)
                    if type(value) is int and value >= 0:
                        counts[key] = value
        elif kind in ("turn.failed", "error"):
            detail = event.get("error", event.get("message"))
            if isinstance(detail, dict):
                detail = detail.get("message") or json.dumps(detail, ensure_ascii=False)
            (errors if kind == "turn.failed" else notices).append(str(detail or kind))
    if failure:
        errors.append(failure)
    if returncode:
        errors.append(f"Codex exited with code {returncode}")
    if not completed:
        errors.append("Missing turn.completed")
    if errors:
        errors = list(dict.fromkeys(notices + errors))
        if stderr.strip():
            errors.append(stderr.strip())
    # exec resume reports the cumulative usage of the entire thread.
    session_usage = counts.copy()
    if previous_session:
        for key, current in session_usage.items():
            previous = (previous_usage or {}).get(key)
            counts[key] = (current - previous if type(previous) is int and
                           current is not None and 0 <= previous <= current else None)
    return dict(session_usage=session_usage, text=message, session_id=session, model=model, status="failed" if errors else "ok",
                error="\n".join(errors) or None, exit_code=returncode, **counts)


def _kill_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill.exe", "/T", "/F", "/PID", str(process.pid)],
                       capture_output=True, check=False)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.kill()


def _windows_sandbox_options(executable, workspace, writable):
    """Check the selected CLI, device and workspace with managed requirements loaded."""
    if os.name != "nt":
        return []
    options = ["-c", "windows.sandbox=mxc", "-a", "never"]
    cmd = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "cmd.exe")
    try:
        probe = subprocess.run(
            [executable, *options, "sandbox", "--include-managed-config",
             "-P", ":workspace" if writable else ":read-only", "-C", str(workspace),
             cmd, "/d", "/c", "echo", "wf-mxc"],
            cwd=workspace, capture_output=True, timeout=15, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return options if probe.returncode == 0 and probe.stdout.strip() == b"wf-mxc" else []


def run_codex(*, workspace, prompt, model=None, session_id=None, writable=False,
              timeout=600, cli_path=None, previous_usage=None):
    """Send UTF-8 prompt on stdin. The engine owns the story-to-session association."""
    root = Path(workspace).resolve()
    executable = cli_path or os.environ.get("CODEX_APP_RUNTIME_CLI_PATH")
    executable = executable or shutil.which("codex.exe" if os.name == "nt" else "codex")
    if not executable:
        return _parse("", "", None, session_id, "Codex executable not found")
    if session_id:
        try:
            UUID(session_id)
        except (ValueError, TypeError, AttributeError):
            return _parse("", "", None, session_id, "Invalid Codex session UUID")
    options = _windows_sandbox_options(str(executable), root, writable)
    args = [str(executable), *options, "exec", "--cd", str(root), "--sandbox",
            "workspace-write" if writable else "read-only"]
    if session_id:
        args += ["resume"]
    args += ["--skip-git-repo-check", "--json"]
    if model:
        args += ["--model", model]
    if session_id:
        args.append(session_id)
    args.append("-")
    try:
        process = subprocess.Popen(args, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, start_new_session=os.name != "nt")
    except OSError as exc:
        return _parse("", "", None, session_id, str(exc))
    failure = None
    try:
        stdout, stderr = process.communicate(prompt.encode("utf-8"), timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(process)
        stdout, stderr = process.communicate()
        failure = f"Codex timed out after {timeout} seconds"
    return _parse(_decode(stdout), _decode(stderr), process.returncode, session_id, failure, previous_usage)

