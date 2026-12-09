import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import pytest

from wf_composer.browser import BrowserService
from wf_composer.store import Store


@contextmanager
def site(*, body=None, redirect=None, pause=None):
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            if self.path == "/slow" and pause:
                entered, proceed = pause
                entered.set()
                proceed.wait(10)
            if self.path == "/redirect" and redirect:
                self.send_response(302)
                self.send_header("Location", redirect)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body or b"""<title>Counter</title><h1>0</h1>
              <button onclick="document.querySelector('h1').innerText++">Increment</button>""")

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", hits
        finally:
            server.shutdown()
            thread.join()


def test_browser_actions_history_frames_and_reconnect(tmp_path):
    store = Store(tmp_path / "state.db")
    with site() as (app, _), site() as (admin, admin_hits):
        options = dict(composer_origin=admin, application_origins=[app], timeout_ms=1000)
        browser = BrowserService(store, **options)
        def act(key, op, **args):
            return browser.browser_use("r", "s", key, {"target": "app", "op": op, **args})
        try:
            opened = act("open", "navigate", url=app)
            assert opened["result"] == {"title": "Counter", "url": app + "/"}, opened
            assert act("before", "read", selector="h1")["result"]["text"] == "0"
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: act("increment", "click", selector="button"), range(2)))
            clicked, repeated = results
            assert clicked["status"] == "ok" and clicked == repeated
            frame = browser.frame("r", "s", clicked["cursor"])
            assert frame.startswith(b"\x89PNG") and frame != browser.frame("r", "s", opened["cursor"])
            assert browser.frame("r", "other", clicked["cursor"]) is None
            history = browser.history("r", "s")
            assert history == browser.history("r", "s")
            assert [r["action_id"] for r in history] == ["open", "before", "increment"]
            assert browser.history("r", "s", after=opened["cursor"], limit=1) == history[1:2]
            assert browser.history("other", "s") == []
            result = act("verify", "inspect", selector="h1", screenshot=False)
            assert result["result"]["text"] == "1" and result["result"]["box"]["width"] > 0
            assert result["missing_frame"]
            failed = act("missing", "read", selector="#missing")
            assert failed["status"] == "error" and failed["frame_available"]
            failed = act("missing2", "read", selector="#missing", screenshot=False)
            assert failed["status"] == "error" and failed["missing_frame"]
            denied = act("admin", "navigate", url=admin)
            assert denied["status"] == "error" and not admin_hits
            with pytest.raises(ValueError, match="different payload"):
                act("increment", "click", selector="h1")
            other = browser.browser_use("r", "other", "first", {"target":"app", "op":"read","selector":"h1"})
            assert other["status"] == "error"
            assert browser.history("r", None)[-1]["story_id"] == "other"
            browser.close_story("r", "s")
            assert act("fresh", "read", selector="h1")["status"] == "error"
            assert browser.frame("r", "s", opened["cursor"]).startswith(b"\x89PNG")
        finally:
            browser.close()
        restored = BrowserService(store, **options)
        try:
            assert restored.history("r", "s")[:3] == history
            assert restored.browser_use("r", "s", "increment", clicked["action"]) == clicked
            assert restored._browser is None
        finally:
            restored.close()


@pytest.mark.parametrize("options", [
    {"application_origins": ["http://127.0.0.2:7000"]},
    {"application_origins": ["https://example.org"]},
    {"documentation_origins": ["http://docs.example.org"]},
    {"documentation_origins": ["https://docs.example.org:7000"]},
    {"documentation_origins": ["https://127.0.0.1:8000"]},
])
def test_origin_configuration(tmp_path, options):
    with pytest.raises(ValueError):
        BrowserService(Store(tmp_path / "state.db"), composer_origin="http://127.0.0.1:7000", **options)


def test_uncertain_click_not_reissued(tmp_path):
    store = Store(tmp_path / "state.db")
    browser = BrowserService(store, composer_origin="http://127.0.0.1:7000")
    action = {"op":"click","selector":"button","target":"app"}
    try:
        with closing(store.connect()) as db, db:
            db.execute("""INSERT INTO browser_actions(run_id,story_id,action_id,action_json,status)
                          VALUES ('r','s','uncertain',?,'running')""", (json.dumps(action, sort_keys=True),))
        result = browser.browser_use("r","s","uncertain",action)
        assert result["status"] == "running" and not result["frame_available"]
        assert browser._browser is None
    finally:
        browser.close()


def test_app_redirect_and_subresource_cannot_reach_composer(tmp_path):
    with site() as (admin, hits):
        content = f'<h1>Allowed</h1><img src="{admin}/frame">'.encode()
        with site(body=content, redirect=admin) as (app, _):
            browser = BrowserService(Store(tmp_path / "scoped.db"), composer_origin=admin,
                                     application_origins=[app], timeout_ms=3000)
            try:
                def navigate(key, url):
                    return browser.browser_use("r", "s", key, {"op":"navigate","target":"app","url":url})
                assert navigate("allowed",app)["status"] == "ok"
                assert navigate("redirect",app + "/redirect")["status"] == "error"
                assert hits == []
            finally:
                browser.close()


def test_reconnect_sees_terminal_update_for_running_action(tmp_path):
    entered, proceed = Event(), Event()
    with site(pause=(entered, proceed)) as (app, _):
        browser = BrowserService(Store(tmp_path / "live.db"), composer_origin="http://127.0.0.1:8000",
                                 application_origins=[app], timeout_ms=10000)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                action = {"op": "navigate", "target": "app", "url": app + "/slow"}
                future = pool.submit(browser.browser_use, "r", "story", "slow", action)
                try:
                    assert entered.wait(10)
                    pending, = browser.history("r", "story")
                    assert pending["status"] == "running" and not pending["missing_frame"]
                finally:
                    proceed.set()
                terminal = future.result(timeout=15)
                assert terminal["status"] == "ok" and terminal["cursor"] == pending["cursor"]
                assert browser.history("r", "story", after=0) == [terminal]
        finally:
            browser.close()
