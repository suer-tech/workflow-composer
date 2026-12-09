"""Observable, scoped Playwright actions. History reads never enter the browser."""
import hashlib
import hmac
import ipaddress
import json
import secrets
import sqlite3
from threading import BoundedSemaphore
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, suppress
from urllib.parse import urlsplit


def _origin(url, *, bare=False):
    if not isinstance(url, str) or any(ord(c) <= 32 or c == "\\" for c in url):
        raise ValueError("Invalid browser URL")
    parts = urlsplit(url)
    if (parts.scheme not in ("https", "http") or not parts.hostname
            or parts.username is not None or parts.password is not None):
        raise ValueError("An HTTP(S) URL without credentials is required")
    if bare and (parts.path not in ("", "/") or parts.query or parts.fragment):
        raise ValueError("Expected an origin without path, query or fragment")
    host = parts.hostname.lower()
    if not host.isascii() or "%" in host:
        raise ValueError("Use a canonical ASCII host")
    port = parts.port if parts.port is not None else (443 if parts.scheme == "https" else 80)
    return parts.scheme, host, port


def _loopback(host):
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


_COLUMNS = """cursor, run_id, story_id, action_id, action_json, status,
              result_json, error, frame IS NOT NULL AS frame_available"""


class BrowserService:
    def __init__(self, store, *, composer_origin, documentation_origins=(),
                 application_origins=(), timeout_ms=10000):
        admin = _origin(composer_origin, bare=True)
        self.origins = {
            "docs": frozenset(_origin(url, bare=True) for url in documentation_origins),
            "app": frozenset(_origin(url, bare=True) for url in application_origins),
        }
        for scheme, host, port in self.origins["docs"]:
            if (scheme != "https" or "." not in host or host.endswith((".localhost", ".local"))
                    or _loopback(host) or port == admin[2]):
                raise ValueError("Documentation requires a public HTTPS origin")
            try:
                address = ipaddress.ip_address(host)
            except ValueError:
                continue
            if not address.is_global:
                raise ValueError("Documentation requires a public HTTPS origin")
        for _, host, port in self.origins["app"]:
            if not _loopback(host) or port == admin[2]:
                raise ValueError("Use a numeric loopback application origin on a separate port")
        if type(timeout_ms) is not int or timeout_ms <= 0:
            raise ValueError("timeout_ms must be positive")
        self.store = store
        self.timeout_ms = timeout_ms
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="story-browser")
        self._capacity = BoundedSemaphore(32)
        self._playwright = None
        self._browser = None
        self._pages = {}
        with closing(store.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS browser_actions(
                cursor INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
                story_id TEXT NOT NULL, action_id TEXT NOT NULL, action_json TEXT NOT NULL,
                status TEXT NOT NULL, result_json TEXT NOT NULL DEFAULT '{}', error TEXT,
                frame BLOB, UNIQUE(run_id, story_id, action_id))""")
            db.execute("""CREATE INDEX IF NOT EXISTS browser_actions_history
                          ON browser_actions(run_id, story_id, cursor)""")

        # The auxiliary database holds an OS-managed lock without blocking normal writes.
        self._owner = sqlite3.connect(str(store.db_path) + ".browser-lock", timeout=0,
                                      check_same_thread=False)
        try:
            self._owner.execute("BEGIN IMMEDIATE")
            self.recover_interrupted()
        except BaseException:
            self._owner.close()
            raise

    def browser_use(self, run_id, story_id, action_id, action):
        if not all(isinstance(s, str) and 0 < len(s.strip()) <= 256
                   for s in (run_id, story_id, action_id)):
            raise ValueError("run_id, story_id and action_id are required")
        if not isinstance(action, dict):
            raise ValueError("action must be an object")
        if not self._capacity.acquire(blocking=False):
            raise RuntimeError("Browser queue is full")
        try:
            payload = json.dumps(action, ensure_ascii=False, sort_keys=True, allow_nan=False)
            if len(payload.encode("utf-8")) > 32768:
                raise ValueError("Browser action exceeds 32 KiB")
            return self._worker.submit(self._execute, run_id, story_id, action_id, payload).result()
        finally:
            self._capacity.release()

    def _execute(self, run_id, story_id, action_id, payload):
        key = (run_id, story_id, action_id)
        action = json.loads(payload)
        has_value = "value" in action
        stored_action = dict(action)
        if has_value:
            stored_action["value"] = "[redacted]"
        # Reserved metadata never comes from the caller.
        if "_value_proof" in action:
            raise ValueError("Reserved action field")
        with closing(self.store.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(f"""SELECT {_COLUMNS} FROM browser_actions
                WHERE run_id=? AND story_id=? AND action_id=?""", key).fetchone()
            if existing:
                recorded = json.loads(existing["action_json"])
                proof = recorded.pop("_value_proof", None)
                if proof:
                    salt, digest = proof
                    same_value = has_value and hmac.compare_digest(self._proof(payload, salt), digest)
                else:
                    same_value = not has_value
                if recorded != stored_action or not same_value:
                    raise ValueError("Action key already used with a different payload")
                return self._entry(existing)
            if has_value:
                salt = secrets.token_hex(16)
                stored_action["_value_proof"] = [salt, self._proof(payload, salt)]
            cursor = db.execute("""INSERT INTO browser_actions
                (run_id, story_id, action_id, action_json, status)
                VALUES (?,?,?,?,'running')""", (*key, json.dumps(stored_action, ensure_ascii=False))).lastrowid

        page = None
        frame = None
        error = None
        result = {}
        try:
            op = action.get("op")
            target = action.get("target")
            if target not in self.origins or not self.origins[target]:
                raise ValueError("No approved origin for target")
            fields = {"navigate": {"url"}, "read": {"selector"}, "click": {"selector"},
                      "inspect": {"selector"}, "fill": {"selector", "value"}}
            if op not in fields or (target == "docs" and op in {"fill", "click"}):
                raise ValueError("Operation unavailable for this target")
            if set(action) - {"op", "target", "screenshot"} != fields[op]:
                raise ValueError("Incorrect action fields")
            if (type(action.get("screenshot", True)) is not bool or
                    any(not isinstance(action[k], str) for k in fields[op])):
                raise ValueError("Invalid action arguments")
            if op == "navigate" and _origin(action["url"]) not in self.origins[target]:
                raise ValueError("URL outside approved scope")
            key = (run_id, story_id, target)
            selected = _origin(action["url"]) if op == "navigate" else None
            if key not in self._pages and selected is None:
                raise ValueError("Navigate to an approved page first")
            page = self._page(key, target, selected)
            if op == "navigate":
                response = page.goto(action["url"], wait_until="domcontentloaded")
                if response and not response.ok:
                    raise ValueError(f"Navigation returned HTTP {response.status}")
                result = {"url": page.url, "title": page.title()}
            else:
                if _origin(page.url) not in self.origins[target]:
                    raise ValueError("Navigate to an approved page first")
                element = page.locator(action["selector"])
                if op == "click":
                    element.click()
                elif op == "fill":
                    element.fill(action["value"])
                else:
                    result = {"text": element.inner_text()[:32000]}
                    if op == "inspect":
                        result["box"] = element.bounding_box()
        except Exception as exc:
            error = str(exc)[:4000] or type(exc).__name__
        if page is not None and action.get("screenshot", True):
            with suppress(Exception):
                if _origin(page.url) in self.origins[target]:
                    frame = page.screenshot(timeout=self.timeout_ms)
        with closing(self.store.connect()) as db, db:
            db.execute("""UPDATE browser_actions SET status=?, result_json=?, error=?, frame=?
                          WHERE cursor=?""", ("error" if error else "ok",
                          json.dumps(result, ensure_ascii=False), error, frame, cursor))
            row = db.execute(f"SELECT {_COLUMNS} FROM browser_actions WHERE cursor=?",
                             (cursor,)).fetchone()
        return self._entry(row)

    @staticmethod
    def _proof(payload, salt):
        return hashlib.scrypt(payload.encode("utf-8"), salt=bytes.fromhex(salt),
                              n=2**14, r=8, p=1).hex()

    def _page(self, key, target, selected):
        if key in self._pages:
            page, allowed = self._pages[key]
            if selected and selected not in allowed:
                raise ValueError("Application origin differs from the selected story origin")
            return page
        allowed = {selected} if target == "app" else self.origins[target]
        if self._playwright is None:
            from playwright.sync_api import sync_playwright
            self._playwright = sync_playwright().start()
        if self._browser is None:
            self._browser = self._playwright.chromium.launch(args=[
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            ])
        context = self._browser.new_context(service_workers="block", accept_downloads=False,
                                            java_script_enabled=target == "app")
        try:
            context.set_default_timeout(self.timeout_ms)
            context.route_web_socket("**/*", lambda ws: ws.close())
            context.route("**/*", lambda route: self._route(route, target, allowed))
            page = context.new_page()
            self._pages[key] = (page, allowed)
            return page
        except Exception:
            context.close()
            raise

    def _route(self, route, target, allowed):
        # Fetch exactly the approved hop. Chromium skips route callbacks on redirects.
        try:
            request = route.request
            if (_origin(request.url) not in allowed or
                    (target == "docs" and request.method != "GET")):
                route.abort("blockedbyclient")
                return
            response = route.fetch(max_redirects=0, timeout=self.timeout_ms)
            try:
                if 300 <= response.status < 400:
                    route.abort("blockedbyclient")
                else:
                    route.fulfill(response=response)
            finally:
                response.dispose()
        except Exception:
            with suppress(Exception):
                route.abort("failed")

    @staticmethod
    def _entry(row):
        action = json.loads(row["action_json"])
        action.pop("_value_proof", None)
        return {"cursor": row["cursor"], "run_id": row["run_id"], "story_id": row["story_id"],
                "action_id": row["action_id"], "action": action,
                "status": row["status"], "result": json.loads(row["result_json"]),
                "error": row["error"], "frame_available": bool(row["frame_available"]),
                "missing_frame": row["status"] != "running" and not row["frame_available"]}

    def history(self, run_id, story_id, *, after=0, limit=100):
        if type(after) is not int or not 0 <= after <= 2**63 - 1 or type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("Invalid browser history cursor or limit")
        params = [run_id]
        scope = "run_id=?"
        if story_id is not None:
            scope += " AND story_id=?"
            params.append(story_id)
        with closing(self.store.connect()) as db:
            rows = db.execute(f"""SELECT {_COLUMNS} FROM browser_actions
                WHERE {scope} AND cursor>? ORDER BY cursor LIMIT ?""",
                (*params, after, limit)).fetchall()
        return [self._entry(row) for row in rows]

    def frame(self, run_id, story_id, cursor):
        if type(cursor) is not int or not 0 <= cursor <= 2**63 - 1:
            raise ValueError("Invalid browser frame cursor")
        with closing(self.store.connect()) as db:
            row = db.execute("""SELECT frame FROM browser_actions
                WHERE run_id=? AND story_id=? AND cursor=?""", (run_id, story_id, cursor)).fetchone()
        return row["frame"] if row else None

    def recover_interrupted(self, run_id=None):
        """Startup recovery, only when the caller owns the database exclusively."""
        where = "status='running'"
        params = ()
        if run_id is not None:
            where += " AND run_id=?"
            params = (run_id,)
        with closing(self.store.connect()) as db, db:
            return db.execute(f"""UPDATE browser_actions SET status='interrupted',
                error='Outcome unknown after interruption; explicit decision required'
                WHERE {where}""", params).rowcount

    def close_story(self, run_id, story_id):
        """Release both contexts. The persisted history remains available."""
        def release():
            for target in self.origins:
                entry = self._pages.pop((run_id, story_id, target), None)
                if entry:
                    entry[0].context.close()
        self._worker.submit(release).result()

    def close(self):
        def stop():
            try:
                if self._browser:
                    self._browser.close()
            finally:
                if self._playwright:
                    self._playwright.stop()
        try:
            self._worker.submit(stop).result()
        finally:
            self._worker.shutdown()
            self._owner.close()
