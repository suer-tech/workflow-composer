"""Opt-in verification of the working directory passed to real Codex Build turns."""
from contextlib import closing
import os
from pathlib import Path
import tempfile
import time
import unittest

from wf_composer.config import factory_preset
from wf_composer.pipeline import Engine
from wf_composer.projects import create_task, open_project
from wf_composer.store import Store


@unittest.skipUnless(os.environ.get("WF_LIVE_PROJECTS") == "1", "requires live Astra CLI")
class LiveBuildWorkspaceTest(unittest.TestCase):
    def test_codex_reports_the_distinct_worktree_for_each_task(self):
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp) / "app.sqlite")
            project = open_project(store, Path(temp) / "repo", init_git=True)
            engine = Engine(store)
            config = factory_preset("fast")
            config["completion"]["auto_commit"] = False
            for name, phase in config["phases"].items():
                phase["enabled"] = name == "build"
                phase["model"] = "gpt-6.2-astra"
                phase["gate"]["mode"] = "off"
            assignment = ("Report the exact current working directory shown in your environment "
                          "context as a plain absolute path. This story requires only that report. "
                          "Keep all files intact.")
            runs = []
            for _ in range(2):
                task = create_task(store, project["id"], assignment)
                runs.append(engine.start(task["id"], config, allow_empty_commit=True))
            directories = []
            for run in runs:
                deadline = time.monotonic() + 300
                while time.monotonic() < deadline:
                    state = engine.state(run)
                    if state["status"] != "running":
                        break
                    time.sleep(.2)
                self.assertEqual(state["status"], "done", state.get("decision"))
                workspace = Path(state["workspace"])
                response = (workspace / ".wf-composer" / "runs" / run).rglob("implementation.md")
                report = next(response).read_text(encoding="utf-8").replace("\\", "/").casefold()
                self.assertIn(workspace.as_posix().casefold(), report)
                with closing(store.connect()) as con:
                    call = con.execute("SELECT model,session_id,status FROM calls "
                                       "WHERE run_id=? AND phase='build'", (run,)).fetchone()
                self.assertEqual((call["model"], call["status"]), ("gpt-6.2-astra", "ok"))
                self.assertTrue(call["session_id"])
                self.assertNotEqual(workspace, Path(project["path"]))
                directories.append(workspace)
                print("Verified Codex cwd", run, workspace.name, call["session_id"], flush=True)
            self.assertNotEqual(*directories)
