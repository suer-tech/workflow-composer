from pathlib import Path
import subprocess
from unittest import TestCase

import test_pipeline_engine as engine_tests
from wf_composer.pipeline import Engine
from wf_composer.phase_quality import _test_graph


class TestFirstRecovery(TestCase):
    def test_graph_requires_complete_statements_and_balanced_node_labels(self):
        for suffix in ("B[", 'B["label]', "B[broken}", "B\nC -->", "B\nC{undecided",
                       "B\nC -->|decline|", "B --> C[valid]\nD--"):
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError, "Mermaid"):
                _test_graph("flowchart TD\nA --> " + suffix)
        graph = 'flowchart TD\nA{"Input [0; 1]?"} -->|yes| B["Keep [value]"]\nA --> C'
        self.assertEqual(_test_graph(graph), graph)

    def test_without_build_detects_changes_only_inside_project(self):
        for repository in ("plain", "no-head", "parent"):
            with self.subTest(repository=repository):
                case = engine_tests.EngineTests()
                self.addCleanup(case.doCleanups)
                case.setUp()
                root = Path(case.project["path"]).resolve()
                if repository != "plain":
                    base = root if repository == "no-head" else root.parent
                    subprocess.run(["git", "init", "-q", str(base)], check=True)
                (root / "test_existing.py").write_text("assert 1\n")
                (root / "old.spec.js").write_text("it('a', () => expect(1).toBe(1))")
                case.enable("test_first")
                case.cfg["phases"]["test_first"]["settings"]["cfg"] = False
                case.cfg["phases"]["test_first"]["gate"]["mode"] = "off"
                attempts = []

                def runner(**kwargs):
                    self.assertEqual(root, Path(kwargs["workspace"]).resolve())
                    attempts.append(True)
                    if len(attempts) == 1:
                        (root.parent / "outside.py").write_text("assert 1\n")
                        (root / ".wf-composer" / "internal.py").write_text("assert 1\n")
                        (root / "app.py").write_text("assert __debug__\n")
                        (root / "app.js").write_text("assert(ready)")
                        (root / "test_existing.py").write_text("# whitespace only\nassert    1\n")
                        (root / "old.spec.js").write_text("/* formatting */ it ('a', () => expect(1).toBe(1))")
                    else:
                        (root / "test_existing.py").write_text("assert 2\n")
                        (root / "new.py").write_text("def test_new():\n    assert 3\n")
                        (root / "old.spec.js").write_text("it('a', () => expect(2).toBe(2))")
                    return {"status": "ok", "text": "Updated tests.", "session_id": "test-first"}

                case.engine = Engine(case.store, runner=runner)
                rid = case.start()
                pause = case.wait(rid, "waiting", "operation_failed")
                self.assertIn("nonempty test files", pause["decision"]["prompt"])
                case.decide(rid, pause, "retry")
                case.wait(rid, "done")
                report = next(root.rglob("test_design.md")).read_text()
                self.assertEqual(report.split("Test files:\n")[1], "- new.py\n- old.spec.js\n- test_existing.py")

    def test_retries_only_invalid_graph_or_missing_files_before_build(self):
        case = engine_tests.EngineTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.enable("test_first", "build")
        phase = case.cfg["phases"]["test_first"]
        phase["settings"]["cfg"] = True
        phase["gate"]["mode"] = "off"
        graph_calls = []
        test_calls = []

        def runner(**kwargs):
            root = Path(kwargs["workspace"])
            prompt = kwargs["prompt"]
            if "Return a Mermaid flowchart mapping conditional paths" in prompt:
                graph_calls.append(prompt)
                answer = "Cannot design the graph." if len(graph_calls) == 1 else (
                    "```mermaid\nflowchart TD\nA{valid} -->|yes| B[accept]\nA -->|no| C[reject]\n```"
                )
            elif "Write runnable tests" in prompt:
                test_calls.append(prompt)
                if len(test_calls) == 1:
                    (root / "test_empty.py").touch()
                    (root / "notes.md").write_text("assert everything")
                    (root / "test_refusal.py").write_text("I cannot create tests.")
                    (root / "implementation.js").write_text(
                        '// test("ignored", run)\nconst help = "expect(x)";\n'
                    )
                    answer = "Cannot write tests."
                else:
                    (root / "cases.py").write_text("assert 1 + 1 == 2\n")
                    answer = "Created cases.py."
            else:
                return case.run_model(**kwargs)
            return {"status": "ok", "text": answer, "session_id": "test-first"}

        case.engine = Engine(case.store, runner=runner)
        rid = case.start(init_git=True, allow_empty_commit=True)
        pause = case.wait(rid, "waiting", "operation_failed")
        self.assertIn("Mermaid", pause["decision"]["prompt"])
        self.assertEqual(len(test_calls), 0)
        root = Path(pause["workspace"])
        self.assertFalse(list(root.rglob("test_paths.md")))
        case.decide(rid, pause, "retry")
        pause = case.wait(rid, "waiting", "operation_failed")
        self.assertIn("nonempty test files", pause["decision"]["prompt"])
        self.assertFalse(list(root.rglob("test_design.md")))
        self.assertFalse((root / "first.txt").exists())
        case.engine = Engine(case.store, runner=runner)
        case.decide(rid, pause, "retry")
        case.wait(rid, "done")
        self.assertEqual((len(graph_calls), len(test_calls)), (2, 2))
        self.assertIn("cases.py", next(root.rglob("test_design.md")).read_text())
        self.assertTrue((root / "first.txt").is_file())
