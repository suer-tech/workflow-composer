"""Local Pi SDK bridge. Only provider/model identifiers travel through workflow configs."""
import json
import hashlib
import os
import shutil
import subprocess
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic

from .codex import public_message, run_codex
from . import ocr_tools

SDK = Path(__file__).parent / "pi"
PROVIDERS = {
    "openai-codex": "OpenAI Codex · ChatGPT", "openai": "OpenAI API",
    "anthropic": "Anthropic", "google": "Google Gemini", "openrouter": "OpenRouter",
    "deepseek": "DeepSeek", "mistral": "Mistral", "xai": "xAI", "groq": "Groq",
}


def pi_limits(options):
    total = options.get("timeout", 3600)
    return {"timeout": total, "idle_timeout": min(total, options.get("idle_timeout", 90))}


class PiContextInterrupted(RuntimeError):
    """Pi exhausted the context after a write. Inspect its ledger before any continuation."""


class PiTimeout(RuntimeError):
    """The local bridge was terminated by a verified deadline."""


def _ocr_definitions(writable, disabled):
    tools = ocr_tools.definitions(disabled)
    if not writable:
        return tools
    if "read" not in disabled:
        for tool in tools:
            if tool["name"] == "get_model_calls":
                schema = tool["parameters"]
                props = dict(schema["properties"], ref={"type": "integer", "minimum": 0, "maximum": 0})
                return (dict(tool, parameters=dict(schema, properties=props)),)
    return ()


def pi_tools(writable, diff, artifacts, disabled=(), checks=(), ocr=False, knowledge=False, scratch=False, journal=()):
    tools = ["read", "ls", "find", "grep"]
    if writable or scratch:
        tools.extend(["edit", "write"])
    if diff:
        tools.append("project_diff")
    if artifacts:
        tools.append("read_artifact")
    if checks:
        tools.append("run_check")
    if ocr:
        tools.extend(tool["name"] for tool in _ocr_definitions(writable, disabled))
    if knowledge and not writable:
        tools.append("read_knowledge")
    return [t for t in (*tools, *journal) if t not in disabled]


def _failure(message):
    return {"status": "failed", "error": message}


def recover_pi_failure(home, workspace, start, end, request):
    """Match a legacy failed invocation without exposing transcript contents or session paths."""
    sessions = home / "sessions"
    prompt = "".join(p["before"] + p["text"] for p in request["parts"])
    if not prompt or not start or not end:
        return None
    start, end = datetime.fromisoformat(start), datetime.fromisoformat(end)
    matches = []
    for path in sessions.glob("*.jsonl"):
        try:
            created = datetime.strptime(path.name[:24], "%Y-%m-%dT%H-%M-%S-%fZ").replace(tzinfo=timezone.utc)
            if not start <= created <= end or path.is_symlink() or path.stat().st_size > 32*1024*1024:
                continue
            with path.open(encoding="utf-8") as file:
                header = json.loads(next(file))
                if Path(header["cwd"]).resolve() != Path(workspace).resolve():
                    continue
                last = None
                for line in file:
                    event = json.loads(line)
                    message = event.get("message", {})
                    if message.get("role") == "user":
                        content = message.get("content")
                        text = content if isinstance(content,str) else "".join(x.get("text","") for x in content)
                        last = text
                    if message.get("role") != "assistant" or last != prompt or message.get("stopReason") != "error":
                        continue
                    if not start <= datetime.fromisoformat(event["timestamp"]) <= end:
                        continue
                    for entry in message.get("diagnostics", []):
                        phase = entry.get("details", {}).get("phase")
                        if (entry.get("type") == "provider_transport_failure" and entry.get("details", {}).get("configuredTransport") != "sse"
                                and not entry.get("details", {}).get("fallbackTransport")
                                and phase in ("before_message_stream_start", "after_message_stream_start")):
                            matches.append(dict(kind="websocket", transport="websocket", recovered=True,
                                                turn=len(request["pi"]["turns"]), phase=phase, stopReason="error",
                                                type="provider_transport_failure"))
        except (ValueError, KeyError, TypeError, OSError, StopIteration, AttributeError):
            continue
    return matches[0] if len(matches)==1 else None


class PiRunner:
    def __init__(self, data_dir):
        # Keep credentials and transcripts out of the checkout even for ./composer-data.
        identity = hashlib.sha256(os.fsencode(Path(data_dir).resolve())).hexdigest()[:20]
        self.home = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "WorkflowComposer/pi" / identity
        self.file = self.home / "connections.json"
        self.lock = Lock()
        self.cancelled = Event()
        self.login_thread = None
        self.pending = self.process = None
        try:
            settings = json.loads(self.file.read_text("utf-8"))
        except FileNotFoundError:
            settings = {}
        self.catalog = settings.get("models", {})
        self.parameters = {}
        self.default_model = settings.get("default")

    def _save(self):
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"models": self.catalog, "default": self.default_model}), encoding="utf-8")
        tmp.replace(self.file)

    def choices(self):
        return [f"pi/{provider}/{model}" for provider, models in self.catalog.items() for model in models]

    def model_catalog(self):
        if self.catalog and not self.parameters and self._status()["ready"]:
            with self.lock:
                if not self.parameters:
                    result = self._invoke(dict(action="catalog", providers=list(self.catalog)))
                    self.parameters = result.get("parameters", {})
        return [dict(id=key, display_name="Pi · " + key[3:], default=key == self.default_model,
                     **self.parameters.get(key, {})) for key in self.choices()]

    def _status(self):
        return {"ready": bool(shutil.which("node") and (SDK / "node_modules/@earendil-works/pi-coding-agent").is_dir()),
                "providers": PROVIDERS, "models": self.catalog, "default": self.default_model, "oauth": self.pending}

    def _invoke(self, body, on_event=None, oauth=False):
        node = shutil.which("node")
        if not node or not (SDK / "node_modules/@earendil-works/pi-coding-agent").is_dir():
            return _failure("Установите Node.js и зависимости Pi SDK.")
        # Do not pass ambient provider credentials or arbitrary Node preload hooks.
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "PATH","PATHEXT","SYSTEMROOT","WINDIR","USERPROFILE","APPDATA","LOCALAPPDATA",
            "HOME","TEMP","TMP","TMPDIR","LANG","HTTP_PROXY","HTTPS_PROXY","NO_PROXY","NODE_EXTRA_CA_CERTS"}}
        with subprocess.Popen([node, str(SDK / "bridge.mjs"), str(self.home)], cwd=SDK,
                              env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            if oauth:
                self.process = proc
                if self.cancelled.is_set():
                    proc.kill()
            running = body["action"] == "run"
            limits = pi_limits(body.get("parameters", {}))
            timeout = limits["timeout"] if running else 200 if oauth else 30
            idle = limits["idle_timeout"] if running else timeout
            run_check = getattr(on_event, "run_check", None) if running and body.get("checks") else None
            diff_reader = getattr(on_event, "project_diff", None) if running else None
            ocr = getattr(on_event,"ocr",None) if running and body.get("ocrTools") else None
            knowledge = getattr(on_event,"read_knowledge",None) if running and not body.get("writable") else None
            story = getattr(on_event,"story_query",None) if running and body.get("storyTools") else None
            checking = Event()
            start = last = monotonic()
            finished = Event()
            expired = None
            cancelled = Event()
            def interrupt():
                if proc.poll() is None:
                    cancelled.set()
                    proc.kill()
            if hasattr(on_event, "register_cancel") and not body.get("writable"):
                on_event.register_cancel(interrupt)
            def watchdog():
                nonlocal expired
                while not finished.is_set():
                    deadline = min(start + timeout, last + idle) if not checking.is_set() else min(start + timeout, monotonic() + 1)
                    if finished.wait(max(0, deadline - monotonic())):
                        return
                    now = monotonic()
                    if now < start + timeout and (checking.is_set() or now < last + idle):
                        continue
                    if proc.poll() is None:
                        expired = "total" if now >= start + timeout else "idle"
                        proc.kill()
                    return
            # Drain stderr concurrently, retaining only known process failure codes.
            process_error = {}
            def drain():
                for chunk in iter(lambda: proc.stderr.read(8192), b""):
                    for marker in (b"ERR_MODULE_NOT_FOUND", b"MODULE_NOT_FOUND", b"ERR_OUT_OF_MEMORY", b"ENOMEM"):
                        if marker in chunk:
                            process_error["code"] = marker.decode()
            reader = Thread(target=drain, daemon=True)
            reader.start()
            timer = Thread(target=watchdog, daemon=True)
            timer.start()
            try:
                result = snapshot = None
                totals, diagnostics = {}, []
                wrote = False
                try:
                    proc.stdin.write(json.dumps(body, ensure_ascii=False).encode() + b"\n")
                    proc.stdin.flush()
                    if not (run_check or diff_reader or ocr or knowledge or story):
                        proc.stdin.close()
                except BrokenPipeError:
                    pass
                for line in proc.stdout:
                    try:
                        event = json.loads(line)
                    except (ValueError, UnicodeError):
                        process_error["code"] = "INVALID_BRIDGE_OUTPUT"
                        continue
                    if not isinstance(event, dict):
                        continue
                    if running and any(k in event for k in ("activity","context_usage","tool","pi","compaction")):
                        last = monotonic()
                    if oauth and event.get("url", "").startswith("https://auth.openai.com/"):
                        self.pending = {"url": event["url"]}
                    elif "checkId" in event and (run_check or diff_reader or ocr or knowledge or story):
                        checking.set()
                        try:
                            if expired or proc.poll() is not None:
                                continue
                            try:
                                if event.get("operation") == "diff" and diff_reader:
                                    response = {"diff":diff_reader()}
                                elif event.get("operation") == "journal" and story:
                                    call = event.get("check", {})
                                    response = story(call.get("name"),call.get("args"))
                                elif event.get("operation") == "knowledge" and knowledge:
                                    response = knowledge(event.get("check"))
                                elif event.get("operation") == "ocr" and ocr:
                                    call = event.get("check", {})
                                    if not any(t["name"] == call.get("name") for t in body["ocrTools"]):
                                        response = {"error":"OCR operation unavailable"}
                                    else:
                                        response = ocr(call.get("name"),call.get("args"))
                                elif event.get("operation", "check") == "check" and run_check:
                                    response = run_check(event.get("check"))
                                else:
                                    response = {"status":"unavailable"}
                            except Exception:
                                response = {"status":"unavailable", "error":"Composer check failed."}
                            reply = {"checkId":event["checkId"], "result":response}
                            proc.stdin.write(json.dumps(reply).encode() + b"\n")
                            proc.stdin.flush()
                        except BrokenPipeError:
                            pass
                        finally:
                            last = monotonic()
                            checking.clear()
                    elif "pi" in event:
                        snapshot = event["pi"]
                    elif "compaction" in event and on_event:
                        info = event["compaction"]
                        status = {"started": "начато", "completed": "завершено", "aborted": "прервано",
                                  "failed": "ошибка"}.get(info.get("status"), "")
                        on_event("agent_message", {"compaction":info, "text":"Pi · Сжатие контекста · " + status})
                    elif "context_usage" in event:
                        totals = event["context_usage"].get("total", {})
                        if on_event:
                            on_event("context_usage", event["context_usage"])
                    elif "activity" in event:
                        if on_event:
                            on_event("model_activity", {"receiving": True})
                    elif "tool" in event:
                        wrote |= not body.get("scratch") and event["tool"] in ("write", "edit")
                        if on_event:
                            message = {"tool": event["tool"], "text": "Pi · " + event["tool"], "file":event.get("file"),
                                       "size":event.get("size"), "duration":event.get("duration")}
                            if (ocr and event["tool"] in ocr_tools.NAMES and "duration" in event
                                    and getattr(ocr, "last_read", None)):
                                message["ocr_read"] = ocr.last_read
                            if run_check and event["tool"] == "run_check" and "duration" not in event:
                                message["active_tool"] = "run_check"
                            on_event("agent_message", message)
                            if event.get("artifact") and event["tool"] == "read_artifact" and story:
                                source = event["artifact"]
                                if source["name"] in body.get("artifacts", {}):
                                    on_event("story_access", {"tool":"read_artifact", "name":source["name"],
                                             "offset":source.get("start",0), "line":source.get("line"),
                                             "search":bool(source.get("search")), "size":event.get("size")})
                    elif "status" in event:
                        result = event
                    elif "diagnostic" in event:
                        issue = event["diagnostic"]
                        diagnostics.append(issue)
                        if on_event and issue.get("retryDelayMs"):
                            mode = " · SSE" if issue.get("retryTransport") == "sse" else ""
                            on_event("agent_message", {"activity":True, "text": f"Pi · сетевой повтор запроса №{issue['turn']}{mode}"})
                exit_code = proc.wait()
                reader.join()
                if cancelled.is_set():
                    result = dict(_failure("Чтение Pi прервано пользователем. Завершённые операции сохранены."),
                                  diagnostic={"kind":"cancelled"})
                elif expired:
                    error = (f"Pi SDK не получал данных {idle} с." if expired == "idle"
                             else f"Pi SDK достиг общего лимита {timeout} с.")
                    result = dict(_failure(error), deadline=expired,
                                  diagnostic={"kind":"timeout", "deadline":expired,
                                              "durationMs":round((monotonic()-start)*1000)})
                elif not result:
                    result = dict(_failure("Процесс Pi SDK завершился без ответа."),
                                  diagnostic={"kind":"process", "exitCode":exit_code, **process_error})
                if result.get("diagnostic") and result["diagnostic"] not in diagnostics:
                    diagnostics.append(result["diagnostic"])
                if diagnostics:
                    if snapshot is None:
                        snapshot = {}
                    snapshot["diagnostics"] = diagnostics
                if snapshot:
                    result["pi"] = snapshot
                if result["status"] != "ok":
                    for key in ("input_tokens", "cached_input_tokens", "output_tokens"):
                        if key in totals:
                            result[key] = totals[key]
                    if wrote:
                        result["write_started"] = True
                return result
            finally:
                finished.set()
                timer.join()
                if proc.poll() is None:
                    proc.kill()
                if oauth:
                    self.process = None

    def preview(self, workspace, model, writable, diff, artifacts, thinking=None, disabled=(), checks=(), ocr=False, knowledge=False, scratch=False, journal=()):
        # Rebuild the Pi system prompt after edits, replacements or override removal.
        def signature(name):
            try:
                info = (Path(workspace) / name).lstat()
            except FileNotFoundError:
                return None
            return info.st_ino, info.st_mtime_ns, info.st_size, info.st_nlink

        revision = (signature("AGENTS.override.md"), signature("AGENTS.md"))
        return self._preview(workspace, model, writable, diff, artifacts, thinking, disabled, revision, tuple(checks), ocr, knowledge, scratch, tuple(journal))

    @lru_cache(maxsize=32)
    def _preview(self, workspace, model, writable, diff, artifacts, thinking, disabled, revision, checks, ocr, knowledge, scratch, journal):
        _, provider, model_id = model.split("/", 2)
        result = self._invoke(dict(action="preview", provider=provider, id=model_id, workspace=str(workspace),
                                   writable=writable, diff="" if diff else None, checks=checks, scratch=scratch,
                                   ocrTools=_ocr_definitions(writable, disabled) if ocr else (),
                                   knowledge=knowledge and not writable, storyTools=journal,
                                   parameters=dict(thinking=thinking,disabled_tools=disabled),
                                   artifacts=dict.fromkeys(artifacts, "")))
        if result["status"] != "ok":
            raise ValueError(result["error"])
        return {"system":result["system"], "definitions":result["definitions"],"thinking":result.get("thinking"),
                "context_window":result.get("context_window")}

    def _connect(self, body):
        result = self._invoke(body, oauth=body["provider"] == "openai-codex" and body["action"] == "login")
        if result["status"] != "ok":
            raise ValueError(result["error"])
        self.parameters = result.get("parameters", {})
        self.catalog = {p: ids for p, ids in result["models"].items() if p in PROVIDERS}
        self._save()

    def _oauth(self):
        try:
            with self.lock:
                self._connect({"action":"login", "provider":"openai-codex"})
            self.pending = None
        except Exception:
            self.pending = None if self.cancelled.is_set() else {
                "error":"Вход не завершён. Проверьте, свободен ли порт 1455, и повторите попытку."}

    def manage(self, body):
        action = body.get("action", "status")
        if action == "status":
            return self._status()
        if action == "cancel":
            self.close()
            return self._status()
        provider = body.get("provider")
        if self.pending is not None and "error" not in self.pending:
            raise ValueError("Дождитесь окончания входа в ChatGPT.")
        with self.lock:
            self.pending = None
            if action == "default":
                model = body.get("model")
                if model is not None and model not in self.choices():
                    raise ValueError("Выберите модель подключённого провайдера.")
                self.default_model = model
                self._save()
            elif action in ("login","logout") and isinstance(provider,str) and provider in PROVIDERS:
                request = {"action":action, "provider":provider}
                if action == "login":
                    if provider == "openai-codex":
                        self.cancelled.clear()
                        self.pending = {"starting":True}
                        self.login_thread = Thread(target=self._oauth,daemon=True)
                        self.login_thread.start()
                        return self._status()
                    key = body.get("key")
                    if not isinstance(key,str) or not key or len(key)>4096 or key.startswith("!") or any(c.isspace() for c in key):
                        raise ValueError("Введите API-ключ без пробелов.")
                    request["key"] = key
                elif (self.default_model or "").startswith(f"pi/{provider}/"):
                    raise ValueError("Сначала выберите другую модель по умолчанию.")
                self._connect(request)
            else:
                raise ValueError("Неизвестный провайдер или действие.")
            return self._status()

    def close(self):
        self.cancelled.set()
        proc = self.process
        if proc is not None and proc.poll() is None:
            proc.kill()
        if self.login_thread:
            self.login_thread.join(timeout=5)

    def __call__(self, *, workspace, prompt, model=None, session_id=None, writable=False,
                 previous_usage=None, on_event=None, diff=None, artifacts=None, parameters=None):
        if model is not None and not isinstance(model, str):
            return _failure("Некорректное имя модели.")
        if parameters and "max_tokens" in parameters:
            # A resumed pre-upgrade run can bypass the current configuration loader.
            parameters = {k: v for k, v in parameters.items() if k != "max_tokens"}
        if not (model or "").startswith("pi/"):
            return run_codex(workspace=workspace, prompt=prompt, model=model, session_id=session_id,
                             parameters=parameters,
                             writable=writable, previous_usage=previous_usage,on_event=on_event)
        if model not in self.choices():
            return _failure("Модель Pi недоступна. Проверьте подключение в разделе «Модели».")
        _, provider, model_id = model.split("/", 2)
        result = self._invoke(dict(action="run", provider=provider,id=model_id, workspace=str(workspace),
                                   prompt=prompt,session_id=session_id,writable=writable,diff=diff,
                                   artifacts=artifacts or {},parameters=parameters or {},
                                   ocrTools=_ocr_definitions(writable, (parameters or {}).get("disabled_tools", ()))
                                   if hasattr(on_event,"ocr") else (),
                                   knowledge=hasattr(on_event,"read_knowledge") and not writable,
                                   scratch=getattr(on_event, "scratch", False),
                                   storyTools=getattr(on_event,"story_tools",()),
                                   liveDiff=hasattr(on_event, "project_diff"), checks=getattr(on_event, "checks", ())),on_event)
        if result["status"] == "ok" and on_event:
            message = public_message(result["text"])
            if message:
                on_event("agent_message",message)
        return dict(result,model=model)
