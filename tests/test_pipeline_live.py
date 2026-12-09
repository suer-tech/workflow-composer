"""Opt-in live CLI acceptance. Set WF_LIVE_CODEX=1 to run against a temporary project."""
import os
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

from wf_composer.config import factory_preset
from wf_composer.pipeline import Engine
from wf_composer.projects import create_task, open_project
from wf_composer.store import Store


@unittest.skipUnless(os.environ.get("WF_LIVE_CODEX") == "1", "requires live Codex access")
class LivePlanningTests(unittest.TestCase):
    def test_planning_only_hybrid_gate_survives_reopen(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            store = Store(path / "smoke.sqlite")
            project = open_project(store, path / "project", key="SMOKE")
            task = create_task(store, project["id"],
                               "Plan adding a Python function trim_label(value: str) -> str to formatter.py. "
                               "Apply str.strip() to remove leading/trailing whitespace only. Include concrete "
                               "tests covering empty input and preservation of internal spaces. Keep it brief.")
            config = factory_preset("fast")
            config["completion"]["auto_commit"] = False
            model = "gpt-6.2-astra"
            for phase, settings in config["phases"].items():
                settings["enabled"] = phase in ("enrich", "plan")
                settings["model"] = model
            enrich = config["phases"]["enrich"]
            enrich["gate"]["mode"] = "off"
            enrich["settings"].update(depth="short", respondent="human", enrichment="auto")
            plan = config["phases"]["plan"]
            plan["settings"].update(engine="plan.md", auto_slice=False)
            plan["gate"].update(mode="hybrid", model=model, human_condition="always")
            engine = Engine(store)
            run_id = engine.start(task["id"], config)
            deadline = time.monotonic() + 480
            answers = 0
            accepted_gate = False
            while time.monotonic() < deadline:
                state = engine.state(run_id)
                if state["status"] == "done":
                    break
                self.assertNotEqual("failed", state["status"], state)
                decision = state.get("decision")
                if decision is None:
                    time.sleep(0.2)
                    continue
                args = {}
                if decision["kind"] == "brief_answer":
                    answers += 1
                    self.assertLessEqual(answers, 3)
                    action = "answer"
                    args = {"answer": "Use Python's str.strip(), accept only strings, preserve all interior "
                                      "whitespace, unit test empty and whitespace-only input as well."}
                elif decision["kind"] == "gate":
                    self.assertFalse(accepted_gate)
                    self.assertEqual("plan", state["phase"])
                    self.assertIn("trim_label", decision["details"]["result"]["text"])
                    engine = Engine(store)
                    self.assertEqual(decision, engine.state(run_id)["decision"])
                    accepted_gate = True
                    action = "accept"
                else:
                    self.fail(f"Unexpected live execution pause in {state['phase']}: {decision}")
                engine.decide(run_id, decision["decision_id"], decision["revision"], action, args)
            else:
                self.fail(f"Timed out waiting for live run {run_id}: {engine.state(run_id)}")
            self.assertTrue(accepted_gate)
            self.assertGreaterEqual(answers, 1)
            artifacts = {a["name"]: Path(state["workspace"]) / a["path"] for a in state["artifacts"]}
            for name in ("brief.md", "context_pack.md", "plan.md", "summary_report.md"):
                self.assertTrue(artifacts[name].is_file(), name)
            self.assertFalse((Path(project["path"]) / ".git").exists())
            with closing(store.connect()) as db:
                rows = db.execute("SELECT * FROM calls WHERE run_id=? ORDER BY started_at", (run_id,)).fetchall()
            self.assertEqual({"enrich", "plan"}, {r["phase"] for r in rows})
            self.assertTrue(any(r["phase"] == "plan" and r["role"] == "reviewer" for r in rows))
            for r in rows:
                self.assertEqual(model, r["model"])
                self.assertEqual("ok", r["status"])
                self.assertTrue(r["session_id"])
                self.assertGreater(r["input_tokens"], 0)
                self.assertGreater(r["output_tokens"], 0)
            report = artifacts["summary_report.md"].read_text(encoding="utf-8")
            for phase in ("enrich", "plan"):
                subset = [r for r in rows if r["phase"] == phase]
                inputs = sum(r["input_tokens"] for r in subset)
                outputs = sum(r["output_tokens"] for r in subset)
                self.assertIn(f"| {phase} | {len(subset)} | {inputs} | {outputs} |", report)
                print(f"run={run_id} phase={phase} calls={len(subset)} input={inputs} output={outputs}")
