"""Exercise the same TCP endpoint and session handshake as the local client."""
import http.client
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.parse import quote

from wf_composer.server import create_server


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.server = create_server(self.root / "data", 0)
        self.addCleanup(self.server.server_close)
        self.worker = threading.Thread(target=self.server.serve_forever)
        self.worker.start()
        self.addCleanup(self.worker.join)
        self.addCleanup(self.server.shutdown)
        self.token = self.request("GET", "/api/session")[1]["token"]

    def request(self, method, path, body=None, headers=None, raw=None):
        headers = dict(headers or {})
        if method == "POST":
            headers = {"Origin": self.server.origin, "X-WF-Token": self.token,
                       "Content-Type": "application/json", **headers}
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        try:
            content = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
            conn.request(method, path, content, headers)
            reply = conn.getresponse()
            data = reply.read()
            value = json.loads(data) if reply.getheader("Content-Type", "").startswith("application/json") else data
            return reply.status, value
        finally:
            conn.close()

    def post(self, path, body):
        code, result = self.request("POST", path, body)
        self.assertEqual(code, 200, result)
        return result

    def project(self):
        return self.post("/api/projects", {"path": str(self.root / "repo"), "key": "QA"})

    def test_request_boundary(self):
        for headers, status in [({"Host": "localhost"}, 403), ({"Origin": "null"}, 403),
                                ({"X-WF-Token": ""}, 403), ({"Content-Type": "text/plain"}, 415)]:
            with self.subTest(headers=headers):
                self.assertEqual(self.request("POST", "/api/projects", {}, headers)[0], status)
        self.assertEqual(self.request("POST", "/api/projects", raw=b"[]")[0], 400)
        self.assertEqual(self.request("GET", "/static/%2e%2e/server.py")[0], 404)
        self.assertEqual(self.request("GET", "/api/projects")[1], [])
        self.assertEqual(self.request("GET", "/api/tasks/no-such-task")[0], 404)

    def test_check_discovery_is_read_only_and_saved_override_can_be_reset(self):
        project = self.project()
        root = Path(project["path"])
        (root / "requirements.txt").write_text("")
        (root / "test_api.py").write_text("raise RuntimeError('preview must not import tests')\ndef test_api(): pass")
        url = "/api/projects/" + project["id"] + "/commands"
        preview = url + "?detect=1"
        detected = self.request("GET", preview)[1]
        assert [x["argv"][2] for x in detected] == ["pytest", "ruff"]
        assert self.request("GET", url)[1] == []
        manual = self.post(url, {"language":"python", "purpose":"test", "argv":["custom"]})
        assert self.request("GET", preview)[1][0] == manual
        assert self.request("POST", url, {**manual,"action":"reset","argv":["stale"]})[0] == 400
        assert self.request("GET", url)[1] == [manual]
        self.post(url, {**manual, "action":"reset"})
        assert self.request("GET", preview)[1] == detected

    def test_concurrent_tasks_and_project_settings(self):
        project = self.project()
        prefix = "/api/projects/" + project["id"]
        self.assertEqual(self.post("/api/projects", {"path": project["path"]})["id"], project["id"])
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = list(pool.map(lambda _: self.post(prefix + "/tasks", {"prompt": "Пример задачи"}), range(2)))
        self.assertEqual({row["number"] for row in tasks}, {1, 2})
        for language in ("python", "js"):
            self.post(prefix + "/commands", {"language": language, "purpose": "test", "argv": [language, "--version"]})
        self.assertEqual(len(self.request("GET", prefix + "/commands")[1]), 2)
        task = "/api/tasks/" + quote(tasks[0]["id"], safe="")
        graph = self.request("GET", task + "/config")[1]
        self.assertEqual(len(graph["phases"]), 8)
        self.post(task + "/config", {"config": graph})
        self.post("/api/templates", {"project_id": project["id"], "name": "A", "config": graph})
        graph["phases"]["build"]["enabled"] = False
        self.post(task + "/config", {"config": graph})
        template = self.request("GET", f"/api/templates?project_id={project['id']}&name=A")[1]
        self.assertTrue(template["phases"]["build"]["enabled"])
        self.assertEqual(self.request("GET", task + "/runs")[1], [])
        self.assertFalse(self.request("GET", task + "/tree")[1]["available"])
        board = self.request("GET", "/api/board")[1]["columns"]
        self.assertEqual(len(board), 10)
        self.assertEqual(len(board[0]["tasks"]), 2)
        for text in ("Один", "Два"):
            self.post(prefix + "/prompts", {"phase": "plan", "role": "executor", "text": text})
        history = self.request("GET", prefix + "/prompts?phase=plan&role=executor")[1]
        self.assertEqual([x["text"] for x in history], ["Один", "Два"])

    def test_planning_run_pause_cursor_and_report(self):
        import time

        self.server.app.engine.runner = lambda **_: {
            "status": "ok", "text": "План проверки", "input_tokens": 12,
            "cached_input_tokens": 0, "output_tokens": 4, "model": "fixture",
        }
        project = self.project()
        task = self.post(f"/api/projects/{project['id']}/tasks", {"prompt": "План"})
        base = "/api/tasks/" + quote(task["id"])
        cfg = self.request("GET", base + "/config")[1]
        for name, phase in cfg["phases"].items():
            phase["enabled"] = name == "plan"
        cfg["phases"]["plan"]["gate"]["mode"] = "human"
        cfg["phases"]["plan"]["settings"]["auto_slice"] = False
        run = self.post(base + "/runs", {"config": cfg})
        path = "/api/runs/" + run["run_id"]

        def await_status(status):
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                state = self.request("GET", path)[1]
                if state["status"] == status:
                    return state
                time.sleep(0.02)
            self.fail(state)

        state = await_status("waiting")
        decision = state["decision"]
        self.assertEqual(decision["kind"], "gate", decision)
        board = self.request("GET", "/api/board")[1]
        self.assertEqual(next(c for c in board["columns"] if c["name"] == "Plan")["tasks"][0]["id"], task["id"])
        body = {"decision_id": decision["decision_id"], "revision": decision["revision"], "action": "accept"}
        self.assertEqual(self.request("POST", path + "/decisions", {**body, "revision": -1})[0], 409)
        self.post(path + "/decisions", body)
        done = await_status("done")
        self.post(path + "/decisions", body)
        self.assertTrue(any(x["name"] == "summary_report.md" for x in done["artifacts"]))
        self.assertIn("План", self.request("GET", path + "/report")[1]["content"])
        self.assertEqual(self.request("GET", path + "/artifact?path=../../../notes.md")[0], 404)
        events = self.request("GET", path + "/events")[1]
        self.assertEqual(self.request("GET", path + "/events?after=" + str(events[-1]["id"]))[1], [])
        markers = self.request("GET", path + "/events?scope=map")[1]
        self.assertIn("phase_completed", {item["kind"] for item in markers})
        self.assertNotIn("agent_message", {item["kind"] for item in markers})
        self.assertTrue(all(set(item) <= {"id", "kind", "phase", "story_id", "payload", "call"}
                            for item in markers))
        self.assertNotIn("request", json.dumps(markers))
        self.assertEqual(self.request("GET", path + "/events?scope=map&after=" +
                                      str(markers[0]["id"]))[1], markers[1:])
        usage = self.request("GET", "/api/analytics?run_id=" + run["run_id"])[1]
        self.assertEqual(usage["total"]["input_tokens"], 12)
        self.assertEqual(next(c for c in self.request("GET", "/api/board")[1]["columns"] if c["name"] == "Done")["tasks"][0]["id"], task["id"])

    def test_hierarchy_and_git_require_explicit_decisions(self):
        project = self.project()
        task = self.post(f"/api/projects/{project['id']}/tasks", {"prompt": "Тест"})
        base = "/api/tasks/" + quote(task["id"])
        draft = [{"id": "E.1", "title": "Эпик", "stories": [{"id":"7.2","title":"Карта"}]}]
        result = self.post(base + "/hierarchy", {"action":"save","epics":draft,"revision":0})
        self.assertEqual(result["accepted"], [])
        self.assertEqual(self.request("POST", base + "/hierarchy", {"action":"discard","revision":0})[0], 409)
        accepted = self.post(base + "/hierarchy", {"action":"accept","revision":1})
        self.assertEqual(accepted["accepted"][0]["stories"][0]["id"], "7.2")
        code, error = self.request("POST", base + "/runs", {})
        self.assertEqual((code, error.get("code")), (409, "init_git"))
        self.assertEqual(self.request("POST", base + "/runs", {"init_git": "no"})[0], 400)
        self.assertFalse((Path(project["path"]) / ".git").exists())
        code, error = self.request("POST", base + "/runs", {"init_git": True})
        self.assertEqual((code, error.get("code")), (409, "empty_commit"))

    def test_second_server_and_crash_recovery_share_one_database_owner(self):
        from contextlib import closing

        data = self.root / "data"
        browser = self.server.app.browser
        with closing(self.server.app.store.connect()) as db, db:
            db.execute("""INSERT INTO browser_actions(run_id,story_id,action_id,action_json,status)
                          VALUES('run','story','click','{}','running')""")
        with self.assertRaises(OSError):
            create_server(data, 0)
        self.assertEqual(browser.history("run", None)[0]["status"], "running")
        self.server.shutdown()
        self.server.server_close()
        with create_server(data, 0) as reopened:
            rows = reopened.app.browser.history("run", None)
            self.assertEqual([row["status"] for row in rows], ["interrupted"])

    def test_shutdown_drains_a_running_phase_to_its_pause(self):
        entered, release = threading.Event(), threading.Event()

        def run(**_):
            entered.set()
            if not release.wait(10):
                raise TimeoutError("test runner timeout")
            return {"status": "ok", "text": "План", "model": "fixture",
                    "input_tokens": 1, "output_tokens": 1, "cached_input_tokens": 0}

        self.server.app.engine.runner = run
        project = self.project()
        task = self.post(f"/api/projects/{project['id']}/tasks", {"prompt": "План"})
        base = "/api/tasks/" + quote(task["id"])
        cfg = self.request("GET", base + "/config")[1]
        for name, phase in cfg["phases"].items():
            phase["enabled"] = name == "plan"
        cfg["phases"]["plan"]["gate"]["mode"] = "human"
        cfg["phases"]["plan"]["settings"]["auto_slice"] = False
        run_id = self.post(base + "/runs", {"config": cfg})["run_id"]
        self.assertTrue(entered.wait(5))
        self.server.shutdown()
        with ThreadPoolExecutor(max_workers=1) as pool:
            close = pool.submit(self.server.server_close)
            try:
                with self.assertRaises(TimeoutError):
                    close.result(0.1)
            finally:
                release.set()
            close.result(10)
        with create_server(self.root / "data", 0) as reopened:
            state = reopened.app.engine.state(run_id)
            self.assertEqual((state["status"], state["decision"]["kind"]), ("waiting", "gate"))
