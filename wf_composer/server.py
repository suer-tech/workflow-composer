"""Loopback HTTP boundary for the local Workflow Composer application."""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import secrets
import sqlite3
from contextlib import ExitStack, closing
from threading import Lock, Thread, current_thread
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit


from .pipeline import Engine


STATIC = Path(__file__).with_name("static")
MAX_BODY = 2 * 1024 * 1024
LOG = logging.getLogger(__name__)


class HttpError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Raw:
    def __init__(self, data, mime):
        self.data = data
        self.mime = mime


class ComposerServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, port, app):
        super().__init__(("127.0.0.1", port), Handler)
        self.app = app
        self.resources = ExitStack()
        self.token = secrets.token_urlsafe(32)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = f"http://{self.host}"

    def server_close(self):
        super().server_close()
        if hasattr(self, "resources"):
            self.resources.close()
            self.app = None


class Handler(BaseHTTPRequestHandler):
    server_version = "WorkflowComposer"

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def send_payload(self, status, raw):
        self.send_response(status)
        self.send_header("Content-Type", raw.mime)
        self.send_header("Content-Length", str(len(raw.data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
                         "form-action 'none'; base-uri 'none'; object-src 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw.data)

    @staticmethod
    def as_json(value):
        return Raw(json.dumps(value, ensure_ascii=False, allow_nan=False).encode(), "application/json; charset=utf-8")

    def read_body(self):
        if self.headers.get_all("Origin") != [self.server.origin]:
            raise HttpError(403, "Источник запроса не совпадает с адресом приложения")
        tokens = self.headers.get_all("X-WF-Token", [])
        if len(tokens) != 1 or not secrets.compare_digest(tokens[0].encode(), self.server.token.encode()):
            raise HttpError(403, "Токен сессии устарел. Обновите страницу")
        if self.headers.get_content_type() != "application/json":
            raise HttpError(415, "Ожидается application/json")
        lengths = self.headers.get_all("Content-Length", [])
        if (self.headers.get("Transfer-Encoding") or len(lengths) != 1 or len(lengths[0]) > 10
                or not lengths[0].isascii() or not lengths[0].isdigit()):
            raise HttpError(400, "Некорректная длина запроса")
        length = int(lengths[0])
        if length > MAX_BODY:
            raise HttpError(413, "Слишком большой запрос")
        def invalid_number(_):
            raise ValueError("Недопустимое число JSON")
        try:
            obj = json.loads(self.rfile.read(length).decode(), parse_constant=invalid_number)
        except (ValueError, RecursionError):
            raise HttpError(400, "Некорректный JSON") from None
        if not isinstance(obj, dict):
            raise HttpError(400, "Ожидается JSON-объект")
        return obj

    def dispatch(self):
        if self.headers.get_all("Host") != [self.server.host]:
            raise HttpError(403, "Недопустимый адрес приложения")
        target = urlsplit(self.path)
        if target.scheme or target.netloc or not target.path.startswith("/"):
            raise HttpError(400, "Некорректный путь")
        parts = [unquote(part, errors="strict") for part in target.path[1:].split("/")]
        if any(part in (".", "..") or any(c in part for c in "/\\:\x00") for part in parts):
            raise HttpError(404, "Ресурс не найден")
        query = parse_qs(target.query, keep_blank_values=True, max_num_fields=40)
        if any(len(values) != 1 for values in query.values()):
            raise HttpError(400, "Повтор параметра запроса")
        params = {name: values[0] for name, values in query.items()}
        write = self.command == "POST"
        body = self.read_body() if write else {}
        if parts[0] == "api":
            if parts[1:] == ["session"] and not write:
                return {"token": self.server.token}
            if write and parts[-1]=="factory-notify":
                params["background"]="1"
            return self.server.app.route(parts[1:], params, body, write)
        if write:
            raise HttpError(405, "Для этого пути доступно только чтение")
        if len(parts) == 1 and not parts[0]:
            parts = ["index.html"]
        elif parts[0] == "static":
            parts = parts[1:]
        path = STATIC.joinpath(*parts).resolve()
        if not path.is_relative_to(STATIC.resolve()) or not path.is_file():
            raise HttpError(404, "Ресурс не найден")
        return Raw(path.read_bytes(), mimetypes.guess_type(path)[0] or "application/octet-stream")

    def serve(self):
        try:
            result = self.dispatch()
            raw = result if isinstance(result, Raw) else self.as_json(result)
            status = 200
        except Exception as exc:
            status, message = classify_error(exc)
            value = {"error": message}
            if self.path.partition("?")[0].endswith("/factory-notify"):
                temporary=any(w in message for w in ("закрыт","места","останавливается","выключен")) or status>=500
                value.update(status="deferred" if temporary else "rejected",retry=temporary)
                if temporary:
                    status=503
            if getattr(exc, "code", None):
                value["code"] = exc.code
            raw = self.as_json(value)
        try:
            self.send_payload(status, raw)
        except (ConnectionError, TimeoutError):
            pass

    do_GET = do_HEAD = do_POST = serve

    def log_message(self, fmt, *args):
        LOG.debug("%s", fmt % args)


def classify_error(exc):
    from .engine_hierarchy import HierarchyConflict
    from .git_ops import GitDecisionRequired
    from .pipeline import DecisionConflict

    if isinstance(exc, HttpError):
        return exc.status, str(exc)
    if isinstance(exc, FileNotFoundError):
        return 404, "Файл или каталог не найден"
    if isinstance(exc, PermissionError):
        return 403, "Доступ запрещён"
    if isinstance(exc, KeyError):
        return 404, "Запись не найдена"
    if isinstance(exc, (DecisionConflict, HierarchyConflict, GitDecisionRequired)):
        return 409, str(exc)
    if isinstance(exc, ValueError):
        return 400, str(exc)
    LOG.exception("Ошибка обработки запроса")
    return 500, "Внутренняя ошибка приложения"

def required(mapping, key, kind=str):
    value = mapping.get(key)
    if type(value) is not kind or (kind is str and not value.strip()):
        raise HttpError(400, f"Некорректное или отсутствующее поле {key}")
    return value


def subset(mapping, names):
    return {name: mapping[name] for name in names.split() if name in mapping}


def num(params, key, default=0):
    try:
        result = int(params.get(key, default))
    except (ValueError, TypeError):
        raise HttpError(400, f"Недопустимое значение {key}") from None
    if not 0 <= result <= 2**63 - 1:
        raise HttpError(400, f"Недопустимое значение {key}")
    return result


def models():
    cache = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "models_cache.json"
    try:
        catalog = json.loads(cache.read_text(encoding="utf-8"))
        entries = catalog.get("models") if isinstance(catalog, dict) else []
        if not isinstance(entries, list):
            entries = []
    except (OSError, ValueError):
        entries = []
    from .config import THINKING
    catalog = {}
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("visibility") == "hide":
            continue
        slug = entry.get("slug")
        if not isinstance(slug, str) or not slug or slug.startswith("pi/"):
            continue
        raw = entry.get("supported_reasoning_levels")
        levels = [v.get("effort") if isinstance(v, dict) else v for v in raw] if isinstance(raw, list) else []
        catalog[slug] = dict(id=slug,display_name="Codex CLI · " + slug,
                             levels=[v for v in THINKING if (v if v != "off" else "none") in levels])
        limit = entry.get("context_window")
        if type(limit) is int and limit > 0:
            catalog[slug]["context_window"] = limit
    return [catalog[key] for key in sorted(catalog)]


class ServerEngine(Engine):
    """Own workers of this server until their current run finishes or pauses."""

    def __init__(self, *args, **kwargs):
        self._workers = set()
        self._run_workers = {}
        self._workers_lock = Lock()
        super().__init__(*args, **kwargs)

    def _launch(self, run_id):
        def drive():
            try:
                self._drive(run_id)
            finally:
                with self._workers_lock:
                    self._workers.discard(current_thread())
                    if self._run_workers.get(run_id) is current_thread():
                        self._run_workers.pop(run_id,None)

        worker = Thread(target=drive, name="wf-" + run_id[:8])
        with self._workers_lock:
            self._workers.add(worker)
            self._run_workers[run_id]=worker
            try:
                worker.start()
            except BaseException:
                self._workers.remove(worker)
                self._run_workers.pop(run_id,None)
                raise

    def watch_workers(self):
        from contextlib import closing
        with closing(self.store.connect()) as db:
            rows = db.execute("""SELECT run_id FROM runs WHERE status='running'
                AND julianday(updated_at)<julianday('now','-30 seconds')""").fetchall()
        for rid, in rows:
            with self._workers_lock:
                if rid in self._run_workers:
                    continue
            self.lost_worker(rid)

    def close(self):
        # HTTP request threads have drained, so no further start/decide can enter.
        with self._workers_lock:
            workers = list(self._workers)
        for worker in workers:
            worker.join()


class Application:
    def __init__(self, data_dir, origin, resources, runner=None):
        from .analytics import AnalyticsService
        from .browser import BrowserService
        from .pi_runner import PiRunner
        from .settings import SettingsService
        from .store import Store

        self.store = Store(Path(data_dir) / "composer.sqlite3")
        self.settings = SettingsService(self.store)
        def origins(name):
            return [x.strip() for x in os.environ.get(name, "").split(",") if x.strip()]
        self.browser = BrowserService(self.store, composer_origin=origin,
            documentation_origins=origins("WF_COMPOSER_DOCUMENTATION_ORIGINS"),
            application_origins=origins("WF_COMPOSER_APPLICATION_ORIGINS"))
        resources.callback(self.browser.close)
        self.pi = PiRunner(data_dir)
        resources.callback(self.pi.close)
        self.engine = ServerEngine(self.store, runner=runner or self.pi, browser=self.browser)
        resources.callback(self.engine.close)
        self.analytics = AnalyticsService(self.store)
        self._start_locks={}
        self._guard = Lock()
        self.phone_lock = Lock()
        self.phone = None
        resources.callback(self.close_phone)
        from .factory import Factory
        self.factory = Factory(self)
        resources.callback(self.factory.close)
        self.engine.recover_reads()

    def start_lock(self,pid):
        with self._guard:
            return self._start_locks.setdefault(pid,Lock())

    def close_phone(self):
        with self.phone_lock:
            if self.phone:
                self.phone.close()
                self.phone = None

    def workflow(self, task_id):
        from .config import factory_preset
        try:
            return self.settings.get_workflow(task_id)
        except KeyError:
            return factory_preset("fast")

    def route(self, path, query, body, write):
        from . import config, projects
        match path:
            case ["project-folder"] if write:
                from .folder_picker import choose_folder
                return {"path": choose_folder()}
            case ["projects"]:
                if write:
                    return projects.open_project(self.store, required(body, "path"),
                        **subset(body, "name key timezone init_git"))
                from contextlib import closing
                entries = projects.list_projects(self.store)
                with closing(self.store.connect()) as db:
                    factories = {pid: (bool(enabled), name or "") for pid, enabled, name in db.execute(
                        "SELECT project_id,json_extract(options,'$.phase_enabled'),"
                        "json_extract(options,'$.name') FROM factory_settings")}
                for entry in entries:
                    if entry["id"] in factories:
                        entry["factory_enabled"], entry["factory_name"] = factories[entry["id"]]
                return entries
            case ["projects", pid, "workspace"] if not write:
                from .project_workspace import project_workspace
                return project_workspace(self.store, pid)
            case ["projects", pid, endpoint]:
                project = projects.get_project(self.store, pid)
                return self.project_route(project, endpoint, query, body, write)
            case ["tasks", tid, *tail] if len(tail) <= 1:
                task = projects.get_task(self.store, tid)
                return self.task_route(task, tail[0] if tail else "", query, body, write)
            case ["runs", rid, *tail] if len(tail) <= 1:
                return self.run_route(rid, tail[0] if tail else "", query, body, write)
            case ["presets"] if not write:
                return config.factory_presets()
            case ["models"] if not write:
                return models() + self.pi.model_catalog()
            case ["connections"] if write:
                return self.pi.manage(body)
            case ["templates"]:
                pid = required(body if write else query, "project_id")
                projects.get_project(self.store, pid)
                if write:
                    return self.settings.save_template(pid, required(body, "name"), required(body, "config", dict))
                if "name" in query:
                    return self.settings.get_template(pid, query["name"])
                return self.settings.list_templates(pid)
            case ["analytics"] if not write:
                return self.analytics.summary(include_returns=query.get("include_returns") == "1",
                    **subset(query, "group_by period project_id task_id run_id story_id agent start end"))
            case ["tariffs"] if not write:
                return self.analytics.tariffs()
            case ["tariffs"] if write:
                return self.analytics.add_tariff(**subset(body, "model effective_from input_usd_per_1k output_usd_per_1k cached_input_usd_per_1k"))
            case ["board"] if not write:
                return self.board(query.get("project_id"))
        raise HttpError(404, "Маршрут не найден")

    def project_route(self, project, endpoint, query, body, write):
        from . import git_ops, projects
        pid = project["id"]
        match endpoint, write:
            case "factory-journal", False:
                from .factory_journal import get
                return get(self.store,pid,query)
            case "factory-journal", True:
                from .factory_journal import write as save_change
                return save_change(self.store,pid,body)
            case "journal-scan", True:
                from .journal_observation import scan
                return scan(self.store,pid,required(body,"id"))
            case "journal-analysis", True:
                from .journal_quality import analyze
                return analyze(self,pid,body)
            case "context", True:
                from .transition_preview import preview
                task = {"id":"","project_id":pid,"prompt":"⟨Задача фабрики после Intake⟩"}
                return preview(self,task,body)
            case "knowledge", _:
                from . import knowledge
                data = knowledge.save(project["path"],body) if write else knowledge.describe(project["path"])
                data["model"] = (self.settings.project_workflow(pid)["phases"]["enrich"]["model"]
                                 or getattr(self.engine.runner,"default_model",None) or "cli/default")
                return data
            case "knowledge-proposal", True:
                from .knowledge_agent import propose
                return propose(self,project,body)
            case "branches", False:
                return git_ops.repo_status(project["path"])
            case "git", True:
                projects.open_project(self.store, project["path"], init_git=True)
                return git_ops.repo_status(project["path"])
            case "tasks", False:
                return projects.list_tasks(self.store, pid)
            case "tasks", True:
                with self.store.transaction() as db:
                    return projects.insert_task(db, pid, required(body, "prompt"), **subset(body, "slug"))
            case "workflow", False:
                return self.settings.project_workflow(pid)
            case "workflow", True:
                return self.settings.save_project_workflow(pid, required(body, "config", dict), body.get("prompts"))
            case "factory-readiness",False:
                from .factory_readiness import describe
                return describe(self,project)
            case "initial-files",False:
                files,excluded=git_ops.initial_files(project)
                return dict(files=files,excluded=excluded)
            case "initial-files",True:
                with self.start_lock(pid):
                    git_ops.initialize_repo(project["path"])
                    return git_ops.initial_commit(project,required(body,"paths",list))
            case "factory-stats", False:
                from . import factory_stats
                return factory_stats.overview(self.store, pid, num(query,"offset"))
            case "factory-board", False:
                return self.factory.board(pid,query.get("since"),delta=query.get("delta")=="1",
                                          offset=num(query,"offset") if "offset" in query else None)
            case "factory-control", True:
                return self.factory.control(pid, body)
            case "factory-phase", False:
                return self.factory.phase(pid)
            case "factory-context", True:
                return self.factory.context(pid, body)
            case "factory-preview", True:
                from .factory import notification_plan
                return notification_plan(body.get("options"), body.get("notification"))
            case "factory", False:
                return self.factory.state(pid)
            case "factory", True:
                return self.factory.save(pid, body)
            case "factory-notify", True:
                return self.factory.notify(pid,body.get("notification"),body.get("delivery_id"),
                                           background=query.get("background")=="1")
            case "factory-check", True:
                return self.factory.submit(pid, body.get("notification", ""))
            case "factory-template-preview",True:
                return self.factory.preview_import(pid,body)
            case "factory-template", False:
                return self.factory.export(pid)
            case "factory-template", True:
                return self.factory.save(pid, body, importing=True)
            case "commands", False:
                saved = projects.list_commands(self.store, pid)
                if query.get("detect") == "1":
                    from .check_detection import discover
                    return saved + [item for purpose in ("test", "lint")
                                    for item in discover(project["path"], purpose, commands=saved)
                                    if item.get("detected")]
                return saved
            case "commands", True:
                if body.get("action") == "reset":
                    return projects.reset_command(self.store, pid, required(body, "language"),
                                                  required(body, "purpose"), required(body, "argv", list))
                return projects.set_command(self.store, pid, required(body, "language"), required(body, "purpose"), required(body, "argv", list))
            case "prompts", True:
                return self.settings.save_prompt(pid, required(body, "phase"), required(body, "role"), required(body, "text"))
            case "prompts", False:
                if "phase" in query or "role" in query:
                    return self.settings.prompt_history(pid, required(query, "phase"), required(query, "role"))
                return self.settings.prompt_snapshot(pid, include_defaults=True)
        raise HttpError(404, "Маршрут проекта не найден")

    def task_route(self, task, endpoint, query, body, write):
        from contextlib import closing
        from . import git_ops
        tid = task["id"]
        match endpoint, write:
            case "", False:
                with closing(self.store.connect()) as db:
                    pin = db.execute("""SELECT p.version, c.started, b.revision,
                        CASE WHEN f.fingerprint LIKE 'followup:%' THEN 'followup'
                             WHEN f.fingerprint LIKE 'replay:%' THEN 'replay'
                             WHEN c.model='Уведомление' THEN 'notifications'
                             WHEN c.id IS NOT NULL THEN 'schedule' END source
                        FROM factory_pins p LEFT JOIN factory_tasks f ON f.task_id=p.task_id
                        LEFT JOIN factory_checks c ON c.id=f.check_id
                        LEFT JOIN factory_task_policy b ON b.task_id=p.task_id
                        WHERE p.task_id=?""", (tid,)).fetchone()
                if not pin:
                    return task
                return dict(task, factory_version=pin["version"],
                            factory_intake={k:pin[k] for k in ("source","started","revision")})
            case "pinned-prompts", False:
                from .factory_flow import pinned_prompts
                with closing(self.store.connect()) as db:
                    return pinned_prompts(db, tid)
            case "config", False:
                return self.workflow(tid)
            case "config", True:
                return self.settings.save_workflow(tid, required(body, "config", dict))
            case "context", True:
                from .transition_preview import preview
                return preview(self, task, body)
            case "runs", False:
                with closing(self.store.connect()) as con:
                    return [dict(row) for row in con.execute(
                        "SELECT run_id,status,phase,story_id,created_at,updated_at FROM runs "
                        "WHERE task_id=? ORDER BY created_at DESC,rowid DESC", (tid,))]
            case "launch-roles", True:
                from .model_context import launch_roles
                from .projects import get_project
                return launch_roles(required(body, "config", dict), self.engine.runner,
                                    project_root=get_project(self.store,task["project_id"])["path"],
                                    ocr_notification=bool(task.get("ocr_run_id")))
            case "runs", True:
                return self.start(task, body)
            case "tree", False:
                return git_ops.task_tree(self.store, tid, run_id=query.get("run_id"))
            case "file", False:
                return git_ops.task_file(self.store, tid, required(query, "path"), run_id=query.get("run_id"))
            case "diff", False:
                return git_ops.task_diff(self.store, tid, query.get("path"), run_id=query.get("run_id"))
            case "hierarchy", _:
                return self.hierarchy(task, body if write else None)
            case "router", True:
                return self.route_config(task, body)
        raise HttpError(404, "Маршрут задачи не найден")

    def run_route(self, rid, endpoint, query, body, write):
        if endpoint == "story-journal" and write:
            from .story_journal import query as journal_query
            # This is a private local inspector. Never publish document bodies on the event stream.
            return journal_query(self.store, rid, body.get("story_id"), body)
        if endpoint == "events" and not write:
            after = num(query, "after")
            if query.get("scope") == "map":
                return self.engine.map_events(rid, after)
            return self.engine.events(rid, after=after)
        state = self.engine.state(rid)
        match endpoint, write:
            case "", False:
                if "prompts" not in state:
                    with closing(self.store.connect()) as con:
                        row = con.execute(
                            "SELECT json_extract(state_json, '$.prompts') FROM runs WHERE run_id=?",
                            (rid,),
                        ).fetchone()
                    state["prompts"] = json.loads(row[0]) if row and row[0] else None
                return state
            case "phone", True:
                from .phone import PhoneAccess
                with self.phone_lock:
                    if not self.phone:
                        self.phone = PhoneAccess(self.engine)
                    return self.phone.manage(rid, body)
            case "context", True:
                from .model_context import recorded_request
                return recorded_request(self.store, rid, required(body, "phase"),
                                        body.get("call_id"), body.get("story_id"), incoming=body.get("incoming") is True,
                                        pi_home=self.pi.home)
            case "control", True:
                return self.engine.request_control(rid, required(body, "action"))
            case "browser", False:
                return self.history(rid, query)
            case "frame", False:
                frame = self.browser.frame(rid, required(query, "story_id"), num(query, "cursor"))
                if not frame:
                    raise HttpError(404, "Кадр отсутствует")
                return Raw(frame, "image/png")
            case "preflight", False:
                from .check_safety import inspect
                from .engine_storage import load_run
                with closing(self.store.connect()) as db:
                    row, snapshot = load_run(db, rid)
                if "verify" not in snapshot["phases"]:
                    return []
                plan = next((r["result"]["text"] for r in reversed(snapshot["results"]) if r["phase"]=="plan"), "")
                return inspect(row["workspace"], state["config"], snapshot["commands"], plan)
            case "versions", False:
                from .attempts import history
                from .engine_storage import load_run
                with closing(self.store.connect()) as db:
                    return history(load_run(db, rid)[1], db, rid)
            case "proposal", True:
                required(body, "epics", list)
                return self.engine.save_proposal(rid, body)
            case "decisions", True:
                args = body.get("args", {})
                if not isinstance(args, dict):
                    raise HttpError(400, "Аргументы решения должны быть объектом")
                return self.engine.decide(rid, required(body, "decision_id"), required(body, "revision", int),
                                          required(body, "action"), args)
            case "report", False:
                path = next((a["path"] for a in state["artifacts"] if a["name"] == "summary_report.md"), None)
                return self.artifact(state, path)
            case "artifact", False:
                return self.artifact(state, required(query, "path"))
        raise HttpError(404, "Маршрут запуска не найден")

    def artifact(self, state, filename):
        if not filename or not any(a["path"] == filename for a in state["artifacts"]):
            raise HttpError(404, "Артефакт ещё недоступен")
        workspace = Path(state["workspace"]).resolve()
        archive=self.store.db_path.parent/"archive"/state["run_id"]
        if not workspace.exists() and archive.is_dir() and archive.resolve()==archive:
            workspace=archive
        root = workspace / ".wf-composer" / "runs" / state["run_id"]
        path = workspace / filename
        if not path.resolve().is_relative_to(root) or path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
            raise HttpError(404, "Файл ещё недоступен")
        return {"content": path.read_text(encoding="utf-8"), "path": filename}

    def board(self, project_id):
        from contextlib import closing
        from .config import PHASES
        phase_names = {phase: phase.replace("_", "-").title() for phase in PHASES}
        cols = {name: [] for name in ("Backlog", *phase_names.values(), "Done")}
        sql = """SELECT t.*,p.name AS project_name,r.run_id,r.status,r.phase,r.story_id,
                        (SELECT e.phase FROM events e WHERE e.run_id=r.run_id
                         AND e.kind='phase_started' AND e.phase!='complete'
                         ORDER BY e.id DESC LIMIT 1) AS active_phase
                 FROM tasks t JOIN projects p ON p.id=t.project_id
                 LEFT JOIN runs r ON r.run_id=(SELECT runs.run_id FROM runs WHERE runs.task_id=t.id
                                               ORDER BY created_at DESC,rowid DESC LIMIT 1)"""
        params = ()
        if project_id:
            sql += " WHERE p.id=?"
            params = (project_id,)
        with closing(self.store.connect()) as con:
            for row in con.execute(sql + " ORDER BY p.name,t.number", params):
                phase = row["active_phase"] or row["phase"]
                name = "Done" if row["status"] == "done" else phase_names.get(phase, "Backlog")
                cols[name].append(dict(row))
        return {"columns": [{"name": name, "tasks": rows} for name, rows in cols.items()]}

    def history(self, rid, query):
        from urllib.parse import quote, urlencode
        after, limit = num(query, "after"), num(query, "limit", 100)
        story = required(query, "story_id") if "story_id" in query else None
        rows = self.browser.history(rid, story, after=after, limit=limit)
        for row in rows:
            if row["frame_available"]:
                params = urlencode({"story_id": row["story_id"], "cursor": row["cursor"]})
                row["frame_url"] = f"/api/runs/{quote(rid, safe='')}/frame?{params}"
        return rows

    def route_config(self, task, body):
        from .projects import get_project
        from .router import route_config
        project = get_project(self.store, task["project_id"])
        return route_config(self.engine.runner, prompt=task["prompt"], modules=body.get("modules", []),
                            current=body.get("config") or self.workflow(task["id"]),
                            workspace=project["path"], model=body.get("model") or self.pi.default_model)

    def start(self, task, body):
        options = subset(body, "base_branch init_git allow_empty_commit merge brief_policy")
        for key in ("init_git", "allow_empty_commit", "merge"):
            if key in options:
                required(options, key, bool)
        if options.get("base_branch") is not None:
            required(options, "base_branch")
        config = required(body, "config", dict) if "config" in body else self.workflow(task["id"])
        # Two simultaneous Start clicks must not allocate two Git worktrees
        # between the engine's active-run check and its durable INSERT.
        with self.start_lock(task["project_id"]):
            return {"run_id": self.engine.start(task["id"], config, **options)}

    def hierarchy(self, task, body=None):
        service, tid = self.engine.hierarchy, task["id"]
        if body is None:
            return service.get(tid)
        revision = required(body, "revision", int)
        match required(body, "action"):
            case "save":
                return service.save_draft(tid, required(body, "epics", list), revision=revision)
            case "accept":
                return service.accept(tid, body.get("epics"), revision=revision)
            case "discard":
                return service.discard(tid, revision=revision)
            case "propose":
                return service.propose(tid, body.get("model") or self.pi.default_model, revision=revision)
        raise HttpError(400, "Неизвестное действие с иерархией")


def create_server(data_dir, port=8765, *, runner=None):
    """Bind the loopback socket first so ephemeral ports have an exact trusted origin."""
    server = ComposerServer(port, None)
    try:
        # BrowserService owns the database lease until all engine workers have drained.
        server.app = Application(data_dir, server.origin, server.resources, runner)
    except sqlite3.OperationalError as exc:
        server.server_close()
        if exc.sqlite_errorcode in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise OSError("Каталог данных занят другим процессом") from exc
        raise
    except BaseException:
        server.server_close()
        raise
    return server
