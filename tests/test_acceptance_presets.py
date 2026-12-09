"""Factory-preset acceptance against a real Git worktree and registered Python tools."""
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from uuid import uuid4

from wf_composer.codex import run_codex
from wf_composer.config import factory_preset
from wf_composer.pipeline import Engine
from wf_composer.projects import create_task, open_project, set_command
from wf_composer.store import Store


BASE = """def response(amount):
    if amount > 0:
        return {"active": True}
    return {"active": False}
"""
UPDATED = BASE.replace("response(amount)", "response(amount, label=None)").replace(
    '{"active": True}', '{"active": True, **({"label": label} if label is not None else {})}'
)
TEST = """from contract import response
assert response(0) == {"active": False}
assert response(1) == {"active": True}
assert response(1, label="gift") == {"active": True, "label": "gift"}
"""
# Mini-project tools intentionally cover one source module and one comparison mutation.
CHECK = '''import ast, json, pathlib, runpy, subprocess, sys, tempfile
p = pathlib.Path("contract.py")
source = p.read_text()
tree = ast.parse(source)
mode = sys.argv[1]
if mode == "test":
    runpy.run_path("cases.py")
elif mode == "lint":
    compile(tree, str(p), "exec")
elif mode == "mutation":
    mutated = source.replace("amount > 0", "amount >= 0")
    assert mutated != source
    with tempfile.TemporaryDirectory() as d:
        path = pathlib.Path(d)
        (path / "contract.py").write_text(mutated)
        (path / "cases.py").write_text(pathlib.Path("cases.py").read_text())
        result = subprocess.run([sys.executable, "cases.py"], cwd=path, capture_output=True)
        assert result.returncode == 1 and b"AssertionError" in result.stderr
        print(json.dumps({"metrics":{"mutants_killed":1}}))
elif mode == "sast":
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    findings = [node.lineno for node in calls if isinstance(node.func, ast.Name)
                and node.func.id in {"eval", "exec"}]
    print(json.dumps({"findings":findings}))
    sys.exit(bool(findings))
elif mode == "complexity":
    branches = [x for x in ast.walk(tree) if isinstance(x, (ast.If, ast.IfExp))]
    print(json.dumps({"metrics":{"cyclomatic":1 + len(branches)}}))
else:
    raise ValueError(mode)
'''


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


class ModelTurns:
    def __init__(self, preset, live=False):
        self.preset, self.live = preset, live
        self.actions = []
        self.classification = None

    def __call__(self, *, workspace, prompt, writable=False, session_id=None, **options):
        root = Path(workspace)
        if "Classify changes to DDD Core" in prompt:
            if self.live:
                evidence = git(root, "diff", "HEAD", "--", "contract.py")
                result = run_codex(workspace=root, model="gpt-6.2-astra", timeout=150,
                                   prompt=prompt + "\nActual diff from this worktree:\n" + evidence)
                self.classification = result
                return result
            answer = json.dumps({"core_changed": True, "contract_changed": True})
        elif "Return only JSON" in prompt and '"verdict"' in prompt:
            self.actions.append("judge" if "Assess this phase output" in prompt else "review")
            answer = '{"verdict":"pass","feedback":"Checked","findings":false}'
        elif "Interview the task owner" in prompt:
            n = 5 if self.preset == "standard" else 1
            answer = json.dumps([f"What should case {i} return?" for i in range(n)])
        elif "Assess all edge cases" in prompt:
            answer = "[]"
        elif "Act as Code Researcher" in prompt:
            answer = "contract.py owns the DDD Core public response contract consumed by billing."
        elif "Produce a technical design" in prompt:
            self.actions.append("architect")
            answer = "Architecture\n```mermaid\nflowchart LR\nBilling --> Core\n```"
        elif "Planning engine: bmad" in prompt:
            self.actions.append("plan")
            answer = "BMAD specification: add optional label to the public core response."
        elif "Return a Mermaid flowchart mapping conditional paths" in prompt:
            self.actions.append("cfg")
            answer = "flowchart LR\nA{amount positive} -->|yes| B{label supplied}\nA -->|no| C[inactive]\nB -->|yes| D[named]\nB -->|no| E[active]"
        elif "Write runnable tests" in prompt:
            assert writable
            self.actions.append("write-tests")
            (root / "cases.py").write_text(TEST)
            answer = "Created cases.py with boundary and label cases."
        elif "Implement this story in the worktree" in prompt:
            assert writable
            self.actions.append("build")
            (root / "contract.py").write_text(UPDATED)
            answer = "Implemented optional label."
        else:
            raise AssertionError("Unexpected model operation: " + prompt[-500:])
        return {"status": "ok", "text": answer, "session_id": session_id or str(uuid4()),
                "input_tokens": 13, "cached_input_tokens": 0, "output_tokens": 3}


class PresetAcceptance(unittest.TestCase):
    def exercise(self, name, live=False):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            git(repo, "config", "user.name", "Preset Fixture")
            git(repo, "config", "user.email", "fixture@example.invalid")
            (repo / "contract.py").write_text(BASE)
            (repo / "checks.py").write_text(CHECK)
            (repo / ".gitignore").write_text("__pycache__/\n")
            git(repo, "add", ".")
            git(repo, "commit", "-qm", "test: seed public core contract")
            store = Store(root / "state" / "composer.sqlite3")
            project = open_project(store, repo, key="AC")
            for purpose in ("test", "lint", "complexity", "sast", "mutation"):
                set_command(store, project["id"], "python", purpose, [sys.executable, "checks.py", purpose])
            task = create_task(store, project["id"],
                               "Add an optional label to the DDD Core public response consumed by the billing task.")
            turns = ModelTurns(name, live)
            engine = Engine(store, runner=turns)
            cfg = factory_preset(name)
            if live:
                cfg["phases"]["build"]["model"] = "gpt-6.2-astra"
            rid = engine.start(task["id"], cfg)
            pauses = []
            deadline = time.monotonic() + (200 if live else 45)
            while time.monotonic() < deadline:
                state = engine.state(rid)
                if state["status"] == "done":
                    break
                if state["status"] == "waiting":
                    d = state["decision"]
                    pauses.append((state["phase"], d["kind"]))
                    if d["kind"] == "brief_answer":
                        action, args = "answer", {"answer":"Use the documented contract."}
                    else:
                        self.assertIn(d["kind"], {"gate", "approve"}, d)
                        if state["phase"] == "architect":
                            self.assertEqual(turns.actions, ["architect", "judge"])
                        action, args = "accept", {}
                    engine.decide(rid, d["decision_id"], d["revision"], action, args)
                else:
                    self.assertEqual(state["status"], "running", state)
                time.sleep(.02)
            self.assertEqual(state["status"], "done", state.get("decision"))
            self.assertEqual((repo / "contract.py").read_text(), BASE)
            runroot = Path(state["workspace"]) / ".wf-composer" / "runs" / rid
            verify = json.loads(next(runroot.rglob("verify.json")).read_text(encoding="utf-8"))
            checks = verify["checks"]
            self.assertTrue(all(c["exit_code"] == 0 for c in checks), checks)
            self.assertEqual([c["purpose"] for c in checks], cfg["phases"]["verify"]["settings"]["checks"])
            reviews = [json.loads(p.read_text(encoding="utf-8")) for p in runroot.rglob("review.json")]
            self.assertEqual(len(reviews), 2)
            self.assertTrue(all(r["verdict"] == "pass" for r in reviews))
            if name == "deep":
                self.assertEqual(pauses, [("enrich","brief_answer"),("architect","gate"),("approve","approve")])
                self.assertLess(turns.actions.index("cfg"), turns.actions.index("write-tests"))
                self.assertLess(turns.actions.index("write-tests"), turns.actions.index("build"))
                self.assertEqual(verify["metrics"]["mutants_killed"], 1)
                self.assertEqual(verify["metrics"]["cyclomatic"], 3)
                for review in reviews:
                    self.assertIn("adversarial", [j["role"] for j in review["judgments"]])
                self.assertIn("flowchart", next(runroot.rglob("test_paths.md")).read_text())
            else:
                self.assertEqual(pauses, [("enrich","brief_answer")] * 5)
                self.assertLess(turns.actions.index("build"), turns.actions.index("write-tests"))
            self.assertIn("plan", turns.actions)
            if live:
                result = turns.classification
                self.assertEqual(result["status"], "ok", result.get("error"))
                with closing(store.connect()) as db:
                    snapshot = json.loads(db.execute("SELECT state_json FROM runs WHERE run_id=?", (rid,)).fetchone()[0])
                self.assertIn("ddd_core", snapshot["signals"])
                self.assertIn("contract", snapshot["signals"])
                print("Live classifier", rid, result.get("session_id"), result.get("model"),
                      result.get("input_tokens"), result.get("output_tokens"), result["text"])

    def test_standard(self):
        self.exercise("standard")

    def test_deep(self):
        self.exercise("deep")

    @unittest.skipUnless(os.environ.get("WF_LIVE_PRESET_CLASSIFIER") == "1", "requires live Astra CLI")
    def test_deep_live_classifier(self):
        self.exercise("deep", live=True)

