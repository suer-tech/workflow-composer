"""Opt-in eight-phase acceptance using real CLI calls in a temporary Git repository."""
from contextlib import closing
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

from wf_composer.config import factory_preset
from wf_composer.pipeline import Engine
from wf_composer.projects import create_task, open_project, set_command
from wf_composer.store import Store


@unittest.skipUnless(os.getenv("WF_LIVE_FULL") == "1", "requires live Astra CLI")
class FullPipeline(unittest.TestCase):
    def test_all_phases(self):
        with tempfile.TemporaryDirectory(prefix="wf-live-full-") as directory:
            root = Path(directory)
            store = Store(root / "state.sqlite")
            project = open_project(store, root / "repo")
            spec = ("Create labels.py with trim_label(s) returning s.strip() for strings, "
                    "raising TypeError otherwise. Write standard-library unittest cases in "
                    "tests/test_labels.py for internal whitespace, empty input and non-strings.")
            task = create_task(store, project["id"], spec)
            set_command(store, project["id"], "python", "test",
                        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"])
            config = factory_preset("fast")
            for phase in config["phases"].values():
                phase["enabled"] = True
                phase["model"] = "gpt-6.2-astra"
                phase["gate"]["model"] = "gpt-6.2-astra"
            config["phases"]["verify"]["settings"].update(checks=["test"], language="python")
            config["phases"]["review"]["settings"]["clean_runs_required"] = 1
            engine = Engine(store)
            rid = engine.start(task["id"], config, init_git=True, allow_empty_commit=True)
            print("Eight-phase run", rid, flush=True)
            approvals = 0
            deadline = time.monotonic() + 1800
            while time.monotonic() < deadline:
                state = engine.state(rid)
                if state["status"] == "done":
                    break
                d = state["decision"]
                if d:
                    if d["kind"] == "brief_answer":
                        action, args = "answer", {"answer": spec}
                    elif d["kind"] == "approve":
                        approvals += 1
                        action, args = "accept", {}
                    else:
                        self.fail(d)
                    engine.decide(rid, d["decision_id"], d["revision"], action, args)
                else:
                    self.assertEqual(state["status"], "running")
                    time.sleep(.5)
            else:
                self.fail(f"Run {rid} timed out")
            self.assertEqual(approvals, 1)
            phases = [event["phase"] for event in engine.events(rid) if event["kind"] == "phase_started"]
            self.assertEqual(list(dict.fromkeys(phases)), [*config["phases"], "complete"])
            workspace = Path(state["workspace"])
            self.assertTrue((workspace / "labels.py").is_file())
            self.assertTrue((workspace / "tests/test_labels.py").is_file())
            self.assertFalse((Path(project["path"]) / "labels.py").exists())
            with closing(store.connect()) as db:
                rows = db.execute("SELECT phase,agent,input_tokens,output_tokens,status FROM calls "
                                  "WHERE run_id=?", (rid,)).fetchall()
            self.assertIn("correctness", {r["agent"] for r in rows})
            self.assertTrue(all(r["status"] == "ok" for r in rows))
            print("Calls", len(rows), "tokens", sum(r["input_tokens"] for r in rows),
                  sum(r["output_tokens"] for r in rows), flush=True)
