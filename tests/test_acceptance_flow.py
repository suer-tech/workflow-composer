"""Acceptance test using the live HTTP application, SQLite and an isolated Git repository."""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from wf_composer.server import create_server


def git(cwd, *args):
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True,
        encoding="utf-8"
    ).stdout.strip()


class Client:
    def __init__(self, data_dir, runner):
        self.server = create_server(data_dir, port=0, runner=runner)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.token = self.request("session")["token"]

    def close(self):
        self.server.shutdown()
        self.thread.join(10)
        self.server.server_close()

    def request(self, route, payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        headers = {}
        if data is not None:
            headers = {"Content-Type": "application/json", "Origin": self.server.origin,
                       "X-WF-Token": self.token}
        request = Request(self.server.origin + "/api/" + route, data=data, headers=headers)
        try:
            with urlopen(request, timeout=15) as result:
                return json.load(result)
        except HTTPError as exc:
            body = exc.read().decode()
            raise AssertionError(f"{request.get_method()} {route}: {exc.code} {body}") from exc


def seed_project(root):
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Acceptance Fixture")
    git(root, "config", "user.email", "acceptance@example.invalid")
    # The registered CLI command checks real files produced by the scripted builder.
    (root / "verify.py").write_text(
        "from pathlib import Path\n"
        "assert Path('first.txt').read_text() == 'complete'\n"
        "p = Path('second.txt')\n"
        "assert not p.exists() or p.read_text() == 'complete'\n",
        encoding="utf-8",
    )
    git(root, "add", "verify.py")
    git(root, "commit", "-m", "test: seed acceptance project")
    return git(root, "rev-parse", "HEAD")


class ScriptedCodex:
    """Replace only the remote LLM turn. All checks still run as child processes."""

    def __init__(self):
        self.builds = []
        self.sessions = {}

    def __call__(self, *, workspace, prompt, model=None, session_id=None,
                 writable=False, **options):
        session_id = session_id or str(uuid4())
        if "Interview the task owner" in prompt:
            response = '["What is the expected output?"]'
        elif "Implement this story in the worktree" in prompt:
            assignment = prompt.partition("Current story: ")[2].partition("\n")[0]
            # A flat task emits its assignment once, with only the ID in the synthetic story.
            if assignment and set(json.loads(assignment))=={"id"}:
                assignment=prompt.partition("Task: ")[2].partition("\n")[0]
            first = assignment.find("FIRST_ASSIGNMENT")
            second = assignment.find("SECOND_ASSIGNMENT")
            if first >= 0 and (second < 0 or first < second):
                story = "first"
            elif second >= 0:
                story = "second"
            else:
                raise AssertionError("Builder received no story assignment")
            self.sessions.setdefault(story, []).append(session_id)
            value = "incomplete" if story == "second" and story not in self.builds else "complete"
            self.builds.append(story)
            assert writable
            target = Path(workspace) / f"{story}.txt"
            if target.exists() and target.read_text(encoding="utf-8") == value:
                response = json.dumps({"status": "already_satisfied", "evidence": f"Verified {target.name} = {value}"})
            else:
                target.write_text(value, encoding="utf-8")
                response = f"Wrote {story}.txt"
        elif "Verify · анализ результатов" in prompt:
            second = Path(workspace) / "second.txt"
            if second.is_file() and second.read_text() != "complete":
                response = json.dumps(dict(route="build", reason="Complete the second assignment"))
            else:
                response = json.dumps(dict(route="review", reason="Both available assignments are complete"))
        elif "Classify changes to DDD Core" in prompt:
            response = json.dumps({"core_changed": False, "contract_changed": False})
        else:
            response = "The expected result is a complete text file for the selected story."
        return {"text": response, "status": "ok", "session_id": session_id, "error": None,
                "exit_code": 0, "input_tokens": 11, "cached_input_tokens": 0, "output_tokens": 3}


def wait_for(client, route, statuses):
    deadline = time.monotonic() + 40
    state = None
    while time.monotonic() < deadline:
        state = client.request(route)
        if state["status"] in statuses:
            return state
        if state["status"] == "failed":
            break
        time.sleep(0.05)
    raise AssertionError(f"Expected {statuses}, received {state!r}")


class AcceptanceFlow(unittest.TestCase):
    def assert_run_evidence(self, db_path, run_id, repository, base_sha, runner):
        with closing(sqlite3.connect(db_path)) as db:
            db.row_factory = sqlite3.Row
            run = db.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
            calls = db.execute("SELECT * FROM calls WHERE run_id=?", (run_id,)).fetchall()
            decisions = db.execute(
                "SELECT * FROM engine_decisions WHERE run_id=? AND action IS NOT NULL", (run_id,)
            ).fetchall()

        self.assertEqual(run["status"], "done")
        self.assertEqual(run["base_sha"], base_sha)
        workspace = Path(run["workspace"]).resolve()
        self.assertNotEqual(workspace, repository.resolve())
        self.assertEqual(git(workspace, "rev-parse", "HEAD"), base_sha)
        self.assertEqual(git(repository, "branch", "--show-current"), "main")
        self.assertNotEqual(git(workspace, "branch", "--show-current"), "main")
        for stem in ("first", "second"):
            self.assertFalse((repository / f"{stem}.txt").exists())
            self.assertEqual((workspace / f"{stem}.txt").read_text(), "complete")

        self.assertEqual(runner.builds, ["first", "second", "second"])
        self.assertEqual(len(set(runner.sessions["second"])), 2)  # Return to Build starts a new session.
        self.assertNotEqual(runner.sessions["first"][0], runner.sessions["second"][0])
        self.assertEqual(len(decisions), 1)
        self.assertTrue(calls)
        build_calls = [c for c in calls if c["phase"] == "build"]
        self.assertEqual({c["story_id"] for c in build_calls}, {"S1", "S2"})
        self.assertEqual({c["model"] for c in build_calls}, {"acceptance-model"})
        self.assertEqual(sum(c["input_tokens"] for c in calls), 11 * len(calls))
        self.assertEqual(sum(c["output_tokens"] for c in calls), 3 * len(calls))
        self.assertEqual(len({c["call_id"] for c in calls}), len(calls))
        report = workspace / ".wf-composer" / "runs" / run_id / "summary_report.md"
        self.assertTrue(report.is_file(), report)
        return report.read_text(encoding="utf-8")

    def configure(self, config):
        phases = config["phases"]
        phases["enrich"]["settings"]["respondent"] = "ai_panel"
        phases["build"]["model"] = "acceptance-model"
        phases["verify"]["settings"].update(language="python", checks=["test"])
        phases["review"]["enabled"] = False
        phases["approve"]["enabled"] = True
        phases["approve"]["settings"]["condition"] = "always"
        config["completion"]["auto_commit"] = False
        return config

    @staticmethod
    def hierarchy():
        return [{"id": "E1", "title": "Files", "description": "Two sequential story assignments.",
                 "stories": [
                     {"id": "S1", "title": "FIRST_ASSIGNMENT", "description": "Create first.txt"},
                     {"id": "S2", "title": "SECOND_ASSIGNMENT", "description": "Create second.txt"}
                 ]}]


    def test_two_stories_one_retry_one_approval_after_restart(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repository, data = root / "repo", root / "application"
            base_sha = seed_project(repository)
            runner = ScriptedCodex()
            client = Client(data, runner)
            try:
                project = client.request("projects", {"path": str(repository), "key": "ACC"})
                pid = project["id"]
                client.request(f"projects/{pid}/commands", {
                    "language": "python", "purpose": "test", "argv": [sys.executable, "verify.py"]
                })
                task = client.request(f"projects/{pid}/tasks", {
                    "prompt": "Produce the two files specified by the selected stories.", "slug": "files"
                })
                self.assertEqual(task["id"], "ACC-1-files")
                route = "tasks/" + task["id"]
                hier = client.request(route + "/hierarchy")
                client.request(route + "/hierarchy", {"action": "accept", "revision": hier["revision"],
                                                       "epics": self.hierarchy()})
                cfg = self.configure(client.request("presets")["fast"])
                client.request(route + "/config", {"config": cfg})
                self.assertEqual(client.request(route + "/config"), cfg)
                run_id = client.request(route + "/runs", {})["run_id"]
                run = "runs/" + run_id
                waiting = wait_for(client, run, {"waiting"})
                self.assertEqual(waiting["phase"], "approve", waiting.get("decision"))
                self.assertIsNone(waiting["story_id"])
                decision = waiting["decision"]
                board = client.request(f"board?project_id={pid}")
                self.assertEqual(
                    [c["name"] for c in board["columns"] if c["tasks"]], ["Approve"]
                )
            finally:
                client.close()

            client = Client(data, runner)
            try:
                self.assertEqual(client.request(run)["decision"], decision)
                self.assertIn("accept", decision["actions"])
                action = "accept"
                payload = {"decision_id": decision["decision_id"], "revision": decision["revision"],
                           "action": action, "args": {}}
                client.request(run + "/decisions", payload)
                wait_for(client, run, {"done"})
                client.request(run + "/decisions", payload)
                with self.assertRaisesRegex(AssertionError, r": 409 "):
                    client.request(run + "/decisions", {**payload, "action": "rework"})
                events = client.request(run + "/events?after=0")
                cursor = events[-2]["id"]
                self.assertEqual(client.request(run + f"/events?after={cursor}"), events[-1:])
                board = client.request(f"board?project_id={pid}")
                self.assertEqual([c["name"] for c in board["columns"] if c["tasks"]], ["Done"])
                report = self.assert_run_evidence(
                    data / "composer.sqlite3", run_id, repository, base_sha, runner
                )
                self.assertEqual(client.request(run + "/report")["content"], report)
                self.assertIn("exit=1", report)
                self.assertIn("exit=0", report)
                self.assertIn("частичный итог", report)
                total = client.request("analytics?run_id=" + run_id)["total"]
                self.assertFalse(total["cost_complete"])
                self.assertEqual(total["input_tokens"], total["calls"] * 11)
                self.assertEqual(total["output_tokens"], total["calls"] * 3)
            finally:
                client.close()


