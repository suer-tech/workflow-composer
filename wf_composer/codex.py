"""Run one Codex turn in a caller-selected project worktree."""
import json
import logging
import os
from pathlib import Path
import shutil
import signal
import subprocess
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack
from uuid import UUID


def _decode(data):
    return data.decode("utf-8", errors="replace")


def _excerpt(text, limit):
    if len(text) <= limit:
        return text
    marker = "\n… [сокращено] …\n"
    remaining = limit - len(marker)
    first = remaining // 2
    return text[:first] + marker + text[-(remaining - first):]


def public_message(text):
    """The browser tool protocol uses agent messages to transport its parameters."""
    if not isinstance(text, str) or not text.strip():
        return None
    if text.lstrip().startswith("{"):
        try:
            parsed = json.loads(text)
        except (ValueError, RecursionError):
            parsed = None
        if isinstance(parsed, dict) and "browser_use" in parsed:
            return None
    return {"text": _excerpt(text, 8192)}


def _public_item(event):
    kind, item = event["type"], event.get("item")
    if not isinstance(item, dict) or kind not in ("item.started", "item.completed"):
        return None
    if item.get("type") == "agent_message" and kind == "item.completed":
        payload = public_message(item.get("text"))
        return ("agent_message", payload) if payload else None
    if item.get("type") != "command_execution" or not isinstance(item.get("command"), str):
        return None
    payload = {"command": _excerpt(item["command"], 2048)}
    if isinstance(item.get("id"), str):
        payload["item_id"] = item["id"][:128]
    if kind == "item.started":
        return "command_started", payload
    output = item.get("aggregated_output")
    payload["output"] = _excerpt(output, 16384) if isinstance(output, str) else ""
    if type(item.get("exit_code")) is int:
        payload["exit_code"] = item["exit_code"]
    return "command_finished", payload


def _read_turn(lines, previous_session, on_event=None):
    counts = dict.fromkeys(("input_tokens", "cached_input_tokens", "output_tokens"))
    session = previous_session
    message = ""
    model = None
    completed = False
    errors = []
    notices = []
    for line in lines:
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                raise ValueError
        except ValueError:
            errors.append("Invalid Codex JSONL record")
            continue
        if on_event:
            public = _public_item(event)
            if public:
                try:
                    on_event(*public)
                except Exception:
                    # A log consumer must never replay a completed workspace write.
                    logging.getLogger(__name__).exception("Codex live log unavailable")
                    on_event = None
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
    return counts, session, message, model, completed, errors, notices


def _result(turn, stderr, returncode, previous_session, failure, previous_usage):
    counts, session, message, model, completed, errors, notices = turn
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


def _parse(stdout, stderr, returncode, previous_session, failure=None, previous_usage=None):
    return _result(_read_turn(stdout.splitlines(), previous_session), stderr, returncode,
                   previous_session, failure, previous_usage)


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


def _communicate(process, prompt, timeout):
    try:
        stdout, stderr = process.communicate(prompt.encode("utf-8"), timeout=timeout)
        return stdout, stderr, None
    except subprocess.TimeoutExpired:
        _kill_tree(process)
        stdout, stderr = process.communicate()
        return stdout, stderr, f"Codex timed out after {timeout} seconds"


def _live_lines(fd, completion):
    pending = bytearray()
    while True:
        finished = completion.done()
        try:
            chunk = os.read(fd, 65536)
        except BlockingIOError:
            # Some CLI descendants may inherit stdout after the CLI itself exits.
            if finished:
                break
            wait([completion], timeout=0.05)
            continue
        if not chunk:
            break
        parts = chunk.split(b"\n")
        for part in parts[:-1]:
            pending.extend(part)
            yield _decode(pending)
            pending.clear()
        pending.extend(parts[-1])
    if pending:
        yield _decode(pending)


def _session_context(workspace, session, prompt):
    """Only take documented text roles from the matching local exec session.
    A journal is partial evidence, not an outbound HTTP capture.
    """
    if not session or str(UUID(session)) != session:
        return None
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    root = (home / "sessions").resolve()
    for path in root.glob(f"*/*/*/rollout-*-{session}.jsonl"):
        if not path.resolve().is_relative_to(root) or not path.is_file():
            continue
        with path.open(encoding="utf-8") as file:
            header = json.loads(next(file))
            meta = header.get("payload", {})
            if (header.get("type") != "session_meta" or meta.get("id") != session
                    or meta.get("source") != "exec" or not meta.get("cwd")
                    or Path(meta["cwd"]).resolve() != workspace):
                continue
            blocks = []
            base = (meta.get("base_instructions") or {}).get("text")
            if isinstance(base, str) and base:
                blocks.append(dict(role="system", text=base))
            context = {}
            matched = False
            metrics = {}
            for line in file:
                record = json.loads(line)
                data = record.get("payload", {})
                if record.get("type") == "turn_context":
                    context = {k:data[k] for k in ("model","effort") if isinstance(data.get(k),str)}
                if matched and record.get("type") == "event_msg" and data.get("type") == "token_count":
                    info = data.get("info")
                    if not isinstance(info, dict):
                        continue
                    limit = info.get("model_context_window")
                    if type(limit) is int and limit > 0:
                        metrics["context_window"] = limit
                    last = info.get("last_token_usage")
                    if isinstance(last, dict):
                        counts = {k:last[k] for k in ("input_tokens", "cached_input_tokens", "output_tokens")
                                  if type(last.get(k)) is int and last[k] >= 0}
                        if counts.get("input_tokens"):
                            metrics["usage"] = counts
                if record.get("type") != "response_item" or data.get("type") != "message":
                    continue
                role = data.get("role")
                if role not in ("developer","user","system"):
                    continue
                text = "\n".join(p["text"] for p in data.get("content", [])
                                 if p.get("type") == "input_text" and isinstance(p.get("text"),str))
                if role == "user":
                    metrics.clear()
                    matched = text.strip() == prompt.strip()
                elif text and not any(b["text"] == text for b in blocks):
                    blocks.append(dict(role=role,text=text))
            if matched and (blocks or context or metrics):
                return dict(blocks=blocks, **context, **metrics)
    return None


def run_codex(*, workspace, prompt, model=None, session_id=None, writable=False,
              timeout=600, cli_path=None, previous_usage=None, on_event=None, parameters=None):
    """Send UTF-8 prompt on stdin. The engine owns the story-to-session association."""
    parameters = parameters or {}
    timeout = parameters.get("timeout", timeout)
    if model == "cli/default":
        model = None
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
    if parameters.get("thinking"):
        level = parameters["thinking"]
        args += ["-c", "model_reasoning_effort=" + json.dumps("none" if level == "off" else level)]
    if model:
        args += ["--model", model]
    if session_id:
        args.append(session_id)
    args.append("-")
    with ExitStack() as resources:
        output = subprocess.PIPE
        if on_event is not None:
            reader, writer = os.pipe()
            resources.callback(os.close, reader)
            output = resources.enter_context(os.fdopen(writer, "wb"))
            os.set_blocking(reader, False)
        try:
            process = subprocess.Popen(args, cwd=root, stdin=subprocess.PIPE, stdout=output,
                                       stderr=subprocess.PIPE, start_new_session=os.name != "nt")
        except OSError as exc:
            return _parse("", "", None, session_id, str(exc))
        if on_event is None:
            stdout, stderr, failure = _communicate(process, prompt, timeout)
            turn = _read_turn(_decode(stdout).splitlines(), session_id)
        else:
            output.close()
            with ThreadPoolExecutor(max_workers=1) as pool:
                # communicate handles potentially large stdin and stderr concurrently
                # and enforces the deadline even if the CLI emits no JSONL line.
                completion = pool.submit(_communicate, process, prompt, timeout)
                try:
                    turn = _read_turn(_live_lines(reader, completion), session_id, on_event)
                    _, stderr, failure = completion.result()
                except BaseException:
                    if process.poll() is None:
                        _kill_tree(process)
                        process.wait()
                    raise
        result = _result(turn, _decode(stderr), process.returncode, session_id, failure, previous_usage)
        if result["status"] == "ok":
            try:
                info = _session_context(root, result.get("session_id"), prompt)
                if info:
                    result["cli"] = info
                    result["model"] = info.get("model") or result.get("model")
            except (OSError,ValueError,TypeError,AttributeError,StopIteration,RuntimeError):
                # Old CLI versions and ephemeral sessions may have no usable journal.
                pass
        return result

