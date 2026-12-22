"""Exercise the file browser and project filter through their HTTP read endpoints."""
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from urllib.parse import urlencode
from urllib.request import urlopen

from wf_composer import git_ops, projects
from wf_composer.server import create_server


class BoardFileBrowserTests(unittest.TestCase):
    def test_board_projects_persisted_phase_events_and_decisions(self):
        from wf_composer.engine_storage import now, record

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with create_server(root / "state", port=0) as server:
                store = server.app.store
                project = projects.open_project(store, root / "repo")
                task = projects.create_task(store, project["id"], "Run phases")
                stamp = now()
                with store.transaction() as con:
                    con.execute("""INSERT INTO runs (run_id,task_id,project_id,workspace,status,
                        revision,config_json,state_json,created_at,updated_at)
                        VALUES ('run',?,?,?,'running',1,'{}','{}',?,?)""",
                        (task["id"], project["id"], project["path"], stamp, stamp))

                def location():
                    board = server.app.board(project["id"])
                    return next((col["name"], card["active_phase"]) for col in board["columns"]
                                for card in col["tasks"] if card["id"] == task["id"])

                self.assertEqual(location(), ("Backlog", None))
                for phase, column in (("enrich", "Enrich"), ("architect", "Architect"),
                                      ("plan", "Plan"), ("test_first", "Test-First"),
                                      ("build", "Build"), ("verify", "Verify"),
                                      ("review", "Review"), ("approve", "Approve")):
                    state = {"status": "running", "task": task, "queue": [{"phase": phase}]}
                    with store.transaction() as con:
                        record(con, "run", state, "phase_started")
                    self.assertEqual(location(), (column, phase))
                for status, column in (("waiting", "Approve"), ("done", "Done")):
                    state["status"] = status
                    with store.transaction() as con:
                        record(con, "run", state, status)
                    self.assertEqual(location(), (column, "approve"))

    def test_project_filter_and_pinned_worktree_diff(self):
        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            server = create_server(root / "state", port=0)
            stack.callback(server.server_close)
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            stack.callback(worker.join)
            stack.callback(server.shutdown)

            def read(route, **query):
                with urlopen(server.origin + "/api/" + route + "?" + urlencode(query),
                             timeout=10) as response:
                    return json.load(response)

            store = server.app.store
            repo = root / "repo"
            project = projects.open_project(store, repo, key="ONE", init_git=True)
            other = projects.open_project(store, root / "other", key="TWO")
            projects.create_task(store, other["id"], "Outside the filter")
            first, second, backlog = [projects.create_task(store, project["id"], prompt)["id"]
                                      for prompt in ("First", "Second", "Unstarted")]
            columns = read("board", project_id=project["id"])["columns"]
            self.assertEqual([col["name"] for col in columns], [
                "Backlog", "Enrich", "Architect", "Plan", "Test-First", "Build",
                "Verify", "Review", "Approve", "Done"])
            self.assertEqual([card["id"] for col in columns for card in col["tasks"]],
                             [first, second, backlog])
            self.assertFalse(read(f"tasks/{backlog}/tree")["available"])
            self.assertFalse(read(f"tasks/{backlog}/diff")["available"])

            def git(*args):
                return subprocess.check_output(["git", "-C", str(repo), "-c", "user.name=Test",
                                                "-c", "user.email=test@example.invalid", *args],
                                               stderr=subprocess.PIPE).decode().strip()

            for filename in ("app.txt", "removed.txt"):
                (repo / filename).write_bytes(b"original\n")
            git("add", "app.txt", "removed.txt")
            git("commit", "-m", "seed")
            start = git("rev-parse", "HEAD")
            first_tree = git_ops.prepare_worktree(store, first, run_id="first-run")
            git_ops.prepare_worktree(store, second, run_id="second-run")
            (repo / "app.txt").write_bytes(b"new main\n")
            git("commit", "-am", "advance base")
            workspace = Path(first_tree["worktree"])
            (workspace / "app.txt").write_bytes(b"first task\n")
            (workspace / "removed.txt").unlink()
            (workspace / "new #1.txt").write_bytes(b"new content\n")
            first_route, second_route = f"tasks/{first}/", f"tasks/{second}/"
            tree = read(first_route + "tree", run_id="first-run")
            self.assertEqual(set(tree["files"]), {"app.txt", "new #1.txt"})
            self.assertEqual(read(second_route + "file", path="app.txt")["content"].strip(), "original")
            diff = read(first_route + "diff", run_id="first-run")
            self.assertEqual(diff["base_sha"], start)
            self.assertEqual(set(diff["files"]), {"app.txt", "removed.txt", "new #1.txt"})
            for line in ("+first task", "-original", "+new content", "deleted file mode"):
                self.assertIn(line, diff["diff"])
            self.assertNotIn("new main", diff["diff"])
            individual = read(first_route + "diff", path="new #1.txt")
            self.assertEqual(individual["files"], ["new #1.txt"])
            self.assertIn("+new content", individual["diff"])
            clean = read(second_route + "diff", run_id="second-run")
            self.assertTrue(clean["available"] and clean["empty"])
            self.assertEqual(clean["diff"], "")

            from playwright.sync_api import expect, sync_playwright

            driver = stack.enter_context(sync_playwright())
            browser = driver.chromium.launch(channel="chrome", headless=True)
            stack.callback(browser.close)
            page = browser.new_page()
            output = page.get_by_role("tabpanel", name="Diff").locator(".mon-output")
            for task, content in ((first, "first task"), (second, "original")):
                page.goto(server.origin + "/#" + urlencode({"p": project["id"], "v": "board", "t": task}))
                expect(page.locator(".project-task-select[aria-pressed=true]")).to_contain_text(task)
                page.get_by_role("button", name="Открыть пульт").click()
                page.get_by_role("button", name="Журнал", exact=True).click()
                page.get_by_role("tab", name="Diff", exact=True).click()
                if task == first:
                    expect(output).to_contain_text("deleted file mode")
                else:
                    expect(output).to_contain_text("Изменений относительно базы запуска нет.")
                page.get_by_role("button", name="app.txt", exact=True).click()
                expect(output.locator("pre")).to_have_text(content)
                page.get_by_role("button", name="Изменения файла app.txt").click()
                if task == first:
                    expect(output).to_contain_text("+first task")
                    expect(output).not_to_contain_text("new content")
                else:
                    expect(output).to_contain_text("Изменений относительно базы запуска нет.")
                expect(output).to_contain_text(start)
