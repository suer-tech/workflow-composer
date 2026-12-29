"""Opt-in paid Codex smoke through the public Engine API and a temporary project."""
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from wf_composer.config import factory_preset
from wf_composer.pipeline import Engine
from wf_composer.projects import create_task, open_project, set_command
from wf_composer.store import Store


@unittest.skipUnless(os.environ.get("WF_LIVE_STORIES") == "1", "requires live Astra CLI")
class LiveStories(unittest.TestCase):
    def test_story_sessions_real_tests_and_selective_rework(self):
        with tempfile.TemporaryDirectory(prefix="wf-live-stories-") as directory:
            root = Path(directory)
            repo = root / "repo"
            repo.mkdir()
            for args in [["init", "-qb", "main"], ["config", "user.name", "Smoke"],
                         ["config", "user.email", "smoke@example.invalid"]]:
                subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
            (repo / "context_pack.md").write_text("Two sequential text transforms. Keep all source files intact.")
            (repo / "verify.py").write_text(
                "from pathlib import Path\n"
                "assert Path('seed.txt').read_text(encoding='utf-8-sig').strip() == 'aurora'\n"
                "p=Path('upper.txt')\n"
                "assert not p.exists() or p.read_text(encoding='utf-8-sig').strip() in ('AURORA','AURORA!')\n")
            for args in [["add", "."], ["commit", "-qm", "seed"]]:
                subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
            store = Store(root / "state.sqlite")
            project = open_project(store, repo)
            task = create_task(store, project["id"], "Implement only the current assigned story, in its worktree.")
            set_command(store, project["id"], "python", "test", [sys.executable, "verify.py"])
            config = factory_preset("fast")
            config["completion"]["auto_commit"] = False
            for name, phase in config["phases"].items():
                phase["enabled"] = name in {"build", "verify", "approve"}
                phase["gate"]["mode"] = "off" if name != "approve" else "human"
                phase["model"] = "gpt-6.2-astra"
            config["phases"]["verify"]["settings"].update(post_code=False, checks=["test"], language="python")
            config["phases"]["approve"]["settings"]["condition"] = "always"
            engine = Engine(store)
            stories = [{"id": "S1", "title": "Write seed.txt containing exactly aurora."},
                       {"id": "S2", "title": "Read seed.txt produced by S1, uppercase its content "
                                              "and write the transformed text to upper.txt. Preserve seed.txt."}]
            run = engine.start(task["id"], config, stories=stories)
            print("Live Astra run", run, flush=True)

            def wait(status):
                deadline = time.monotonic() + 1200
                while time.monotonic() < deadline:
                    current = engine.state(run)
                    if current["status"] in {"done", "failed", "waiting"}:
                        self.assertEqual(current["status"], status, current["decision"])
                        if status == "waiting":
                            self.assertEqual(current["decision"]["kind"], "approve", current["decision"])
                        return current
                    time.sleep(.5)
                self.fail("Astra smoke timeout")

            state = wait("waiting")
            worktree = Path(state["workspace"])
            seed = (worktree / "seed.txt").read_bytes()
            self.assertEqual((worktree / "upper.txt").read_text(encoding="utf-8-sig").strip(), "AURORA")
            def decide(state, action, args):
                decision = state["decision"]
                engine.decide(run, decision["decision_id"], decision["revision"], action, args)
            decide(state, "rework", {"story_ids": ["S2"], "phase": "build",
                                     "feedback": "Append a single exclamation mark to the uppercase result. "
                                                 "The final contents of upper.txt must be AURORA!."})
            state = wait("waiting")
            self.assertEqual((worktree / "upper.txt").read_text(encoding="utf-8-sig").strip(), "AURORA!")
            self.assertEqual((worktree / "seed.txt").read_bytes(), seed)
            decide(state, "accept", {})
            wait("done")
            with closing(store.connect()) as db:
                records = list(db.execute("SELECT story_id,session_id,input_tokens,output_tokens,status "
                                          "FROM calls WHERE run_id=? ORDER BY started_at", (run,)))
            sessions = {story["id"]: {r["session_id"] for r in records if r["story_id"] == story["id"]}
                        for story in stories}
            self.assertTrue(all(ids and None not in ids for ids in sessions.values()))
            self.assertGreater(len(sessions["S2"]),len(sessions["S1"]))
            self.assertFalse(sessions["S1"] & sessions["S2"])
            self.assertTrue(all(r["status"] == "ok" for r in records))
            print("Live Astra sessions:", {k: list(v) for k,v in sessions.items()},
                  "calls", len(records), "input", sum(r["input_tokens"] or 0 for r in records),
                  "output", sum(r["output_tokens"] or 0 for r in records), flush=True)
            builds = [e["story_id"] for e in engine.events(run)
                      if e["phase"] == "build" and e["kind"] == "phase_started"]
            self.assertEqual(builds, ["S1", "S2", "S2"])


if __name__ == "__main__":
    unittest.main()
