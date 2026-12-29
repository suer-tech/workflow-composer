import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import zipfile

from wf_composer.phase_quality import execute_quality, _python_tool, _run


class Context:
    def __init__(self, path):
        self.workspace = Path(path)
        self.task = {"prompt": "implement total"}
        self.story = {"title": "total"}
        self.config = {"phases": {
            "test_first": {"enabled": False, "settings": {"cfg": True}},
            "verify": {"settings": {"post_code": False, "checks": ["test"], "language": "python"}},
            "review": {"gate": {"mode": "agent"}, "settings": {
                "roles": [], "adversarial": False, "threshold_verdict": "pass", "thresholds": {}
            }}
        }}
        self.data = {}
        self.commands = []
        self.files = {}
        self.calls = []
        self.questions = []
        self.replies = []

    def call(self, prompt, role="executor", writable=False, reviewer=None, *, stage=None):
        self.calls.append((prompt, role, writable))
        return self.replies.pop(0)

    def ask(self, kind, prompt, actions, details=None):
        self.questions.append(details)
        return {"action": "reject"}

    def artifact(self, name, text):
        self.files[name] = text

    def read(self, name):
        return self.files.get(name, "")

    def register(self, purpose, script, language="python"):
        self.commands.append({"language": language, "purpose": purpose,
                              "argv": [sys.executable, "-c", script]})


class QualityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ctx = Context(temp.name)

    def test_check_runs_in_worktree_with_exact_language_and_coverage_is_advisory(self):
        ctx = self.ctx
        (ctx.workspace / "input.txt").write_text("ok")
        ctx.register("test", "from pathlib import Path; assert Path('input.txt').read_text()=='ok'; "
                     """print('{"coverage":{"code":0,"branch":51}}')""")
        ctx.register("test", "raise SystemExit(4)", "other")
        v = execute_quality(ctx, "Verify")
        self.assertEqual(v["coverage"], {"code": 0, "branch": 51})
        self.assertFalse(v["observations"])
        self.assertEqual(len(v["checks"]), 1)

    def test_failed_lint_preserves_observations_without_deciding_a_route(self):
        ctx = self.ctx
        ctx.config["phases"]["verify"]["settings"]["checks"] = ["lint"]
        ctx.register("lint", """print('{"metrics":{"crap":1}}'); raise SystemExit(3)""")
        result = execute_quality(ctx, "Verify")
        self.assertIn("lint exit=3", result["observations"])
        self.assertNotIn("defect", result)
        self.assertEqual(result["metrics"]["crap"], 1)
        self.assertEqual(ctx.calls, [])

    def test_missing_registered_command_is_prepared_and_really_executed(self):
        ctx = self.ctx
        test_root = ctx.workspace / "tests"
        test_root.mkdir()
        (test_root / "test_real.py").write_text("import unittest\nclass Real(unittest.TestCase):\n"
                                               "    def test_real(self): self.assertEqual(4, 2+2)\n")
        result = execute_quality(ctx, "Verify")
        self.assertIn("Ran 1 test", result["checks"][0]["output"])
        self.assertFalse(result["observations"])
        self.assertFalse(ctx.calls)

    def test_unknown_command_needs_explicit_registration(self):
        ctx = self.ctx
        ctx.replies.append(json.dumps({"argv": [sys.executable, "-c", "open('escaped','w').close()"]}))
        with self.assertRaisesRegex(ValueError, "declined"):
            execute_quality(ctx, "Verify")
        self.assertFalse((ctx.workspace / "escaped").exists())
        self.assertIn("argv", ctx.questions[0])

    def test_threshold_equality_missing_and_hybrid_decision(self):
        ctx = self.ctx
        review = ctx.config["phases"]["review"]
        review["gate"]["mode"] = "hybrid"
        review["settings"]["thresholds"] = {"crap": 15, "duplication": 0, "cognitive": 8}
        ctx.files["verify.json"] = '{"metrics":{"crap":18,"duplication":0}}'
        result = execute_quality(ctx, "Review")
        self.assertTrue(result["defect"])
        self.assertEqual(ctx.questions, [{"metric": "crap", "threshold": 15, "value": 18}])

    def test_hybrid_agent_reject_without_human(self):
        ctx = self.ctx
        review = ctx.config["phases"]["review"]
        review["gate"]["mode"] = "hybrid"
        review["settings"].update(threshold_verdict="reject", thresholds={"crap": 15})
        ctx.files["verify.json"] = '{"metrics":{"crap":18}}'
        self.assertTrue(execute_quality(ctx, "Review")["defect"])
        self.assertFalse(ctx.questions)

    def test_selected_static_roles_and_adversarial(self):
        ctx = self.ctx
        review = ctx.config["phases"]["review"]["settings"]
        review.update(roles=["architecture_compliance"], adversarial=True)
        ctx.files.update({"verify.json": '{"scanner_signals":["unsafe pattern"]}',
                          "context_pack.md": "Use repository boundary"})
        ctx.replies.extend(['{"verdict":"pass","feedback":"ok"}',
                            '{"verdict":"pass","feedback":"scanner pattern is a literal"}'])
        result = execute_quality(ctx, "Review")
        self.assertFalse(result["defect"])
        self.assertTrue(result["dismissed_security"])
        self.assertIn("Use repository boundary", ctx.calls[0][0])
        self.assertTrue(all(c[1:] == ("reviewer", False) for c in ctx.calls))

    def test_passive_har_reads_only_local_recorded_responses(self):
        ctx = self.ctx
        ctx.config["phases"]["verify"]["settings"]["checks"] = ["dast"]
        ctx.commands.append({"language": "python", "purpose": "dast", "argv": ["passive-har", "app.har"]})
        path = ctx.workspace / "app.har"
        entry = {"request": {"url": "http://127.0.0.1:8080/private?q=SECRET"}, "response": {
            "headers": [{"name": "Content-Type", "value": "text/html"}]}}
        path.write_text(json.dumps({"log": {"entries": [entry]}}))
        result = execute_quality(ctx, "Verify")
        self.assertFalse(result["observations"])
        self.assertEqual(result["scanner_signals"][0]["rule"], "html-response-nosniff")
        self.assertNotIn("SECRET", result["checks"][0]["output"])
        entry["response"]["headers"].append({"name": "X-Content-Type-Options", "value": "nosniff"})
        ctx.data.clear()
        path.write_text(json.dumps({"log": {"entries": [entry]}}))
        clean = execute_quality(ctx, "Verify")
        self.assertFalse(clean["scanner_signals"])
        self.assertEqual(clean["checks"][0]["exit_code"], 0)

    def test_passive_profile_rejects_external_paths_and_executables(self):
        ctx = self.ctx
        ctx.config["phases"]["verify"]["settings"]["checks"] = ["dast"]
        for argv in [["custom-target-scanner", "app.har"], ["passive-har", "../app.har"]]:
            ctx.commands[:] = [{"language": "python", "purpose": "dast", "argv": argv}]
            with self.assertRaises(ValueError):
                execute_quality(ctx, "Verify")

    def test_passive_cookie_check_handles_duplicate_headers_and_external_entries(self):
        from wf_composer.passive_har import inspect_har
        response = {"headers": [
            {"name": "Set-Cookie", "value": "auth=SECRET; HttpOnly"},
            {"name": "Set-Cookie", "value": "pref=42; Secure; HttpOnly"}]}
        entries = [{"request": {"url": url}, "response": response} for url in
                   ("https://example.invalid", "https://[::1]:8000")]
        path = self.ctx.workspace / "local.har"
        path.write_text(json.dumps({"log": {"entries": entries}}))
        observed = inspect_har(path)
        self.assertEqual(observed["inspected_responses"], 1)
        self.assertEqual([(f["entry"], f["rule"]) for f in observed["findings"]],
                         [(1, "https-cookie-secure")])
        self.assertNotIn("SECRET", json.dumps(observed))

    def test_sast_reports_findings_but_failed_scanner_is_a_failure(self):
        ctx = self.ctx
        ctx.config["phases"]["verify"]["settings"]["checks"] = ["sast"]
        ctx.register("sast", """print('{"findings":["x"]}');raise SystemExit(1)""")
        result = execute_quality(ctx, "Verify")
        self.assertFalse(result["observations"])
        self.assertEqual(result["scanner_signals"], ["x"])
        ctx.commands.clear()
        ctx.register("sast", "raise SystemExit(2)")
        self.assertTrue(execute_quality(ctx, "Verify")["observations"])

    def test_post_code_tests_run_only_without_test_first_and_cfg_precedes_tests(self):
        ctx = self.ctx
        ctx.config["phases"]["verify"]["settings"].update(checks=[], post_code=True)
        ctx.config["phases"]["test_first"]["enabled"] = True
        graph = "flowchart TD\nA --> B"
        ctx.replies.extend([graph, "tests written"])
        original_call = ctx.call
        def generate(prompt, **kwargs):
            if kwargs.get("writable"):
                (ctx.workspace / "test_total.py").write_text("def test_total():\n    assert 1\n")
            return original_call(prompt, **kwargs)
        with patch.object(ctx, "call", side_effect=generate):
            execute_quality(ctx, "Test-First")
        execute_quality(ctx, "Verify")
        self.assertEqual(len(ctx.calls), 2)
        self.assertIn(graph, ctx.calls[1][0])
        ctx.config["phases"]["test_first"]["enabled"] = False
        ctx.data.clear()
        ctx.replies.append("Не смог добавить тесты.")
        with self.assertRaisesRegex(ValueError, "nonempty test files"):
            execute_quality(ctx, "Verify")
        ctx.replies.append("post-code tests")
        def post_code(prompt, **kwargs):
            (ctx.workspace / "test_total.py").write_text("def test_total():\n    assert 2 + 2 == 4\n")
            return original_call(prompt, **kwargs)
        with patch.object(ctx, "call", side_effect=post_code):
            execute_quality(ctx, "Verify")
        self.assertIn("post-code tests", ctx.read("test_design.md"))
        self.assertIn("test_total.py", ctx.read("test_design.md"))

    def test_argv_timeout_and_missing_executable(self):
        self.assertIn("timed out", _run(self.ctx.workspace, [sys.executable, "-c", "import time; time.sleep(2)"], .05)["error"])
        self.assertIsNone(_run(self.ctx.workspace, ["nonexistent-composer-test-executable"])["exit_code"])

    def test_timeout_is_an_observation_and_never_a_defect_decision(self):
        ctx = self.ctx
        ctx.register("test", "import time; time.sleep(2)")
        ctx.commands[0]["timeout"] = .05
        measurements = execute_quality(ctx, "Verify")
        self.assertNotIn("defect", measurements)
        self.assertNotIn("decision", measurements)
        check, = measurements["checks"]
        self.assertIsNone(check["exit_code"])
        self.assertIn("timed out", check["error"])
        self.assertIn("measurement_warning", check)
        self.assertIn("verify.json", ctx.files)

    def test_recheck_reuses_only_test_code_still_present(self):
        ctx = self.ctx
        ctx.state, ctx.item, ctx.sid = {}, {}, 'story'
        ctx.config["phases"]["verify"]["settings"].update(checks=[], post_code=True)
        path = ctx.workspace / "test_new.py"
        def generate(prompt, **kwargs):
            path.write_text("def test_new():\n    assert 2 + 2 == 4\n")
            return "Added test_new"
        with patch.object(ctx, "call", side_effect=generate) as writer:
            execute_quality(ctx, "Verify")
            ctx.item = {"recheck": True}
            ctx.data.clear()
            execute_quality(ctx, "Verify")
            self.assertEqual(writer.call_count, 1)
            path.unlink()
            execute_quality(ctx, "Verify")
            self.assertEqual(writer.call_count, 2)

    def test_verify_replay_reuses_completed_local_command(self):
        ctx = self.ctx
        ctx.register("test", "from pathlib import Path; p=Path('count'); p.write_text(p.read_text()+'1' if p.exists() else '1')")
        execute_quality(ctx, "Verify")
        execute_quality(ctx, "Verify")
        self.assertEqual((ctx.workspace / "count").read_text(), "1")

    def test_installs_missing_python_tool_in_temporary_worktree_from_local_wheel(self):
        ctx = self.ctx
        wheel = ctx.workspace / "wf_probe_qa-1.0-py3-none-any.whl"
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr("wf_probe_qa.py", "token=47")
            archive.writestr("wf_probe_qa-1.0.dist-info/METADATA",
                             "Metadata-Version: 2.1\nName: wf-probe-qa\nVersion: 1.0\n")
            archive.writestr("wf_probe_qa-1.0.dist-info/WHEEL",
                             "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
            archive.writestr("wf_probe_qa-1.0.dist-info/RECORD", "")
        # Isolate installer environment from concurrent Git tests on Windows.
        install = subprocess.run(
            [sys.executable, "-c", "from pathlib import Path; import sys; "
             "from wf_composer.phase_quality import _python_tool; "
             "print(_python_tool(Path(sys.argv[1]), 'wf_probe_qa'))", str(ctx.workspace)],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True,
            env=dict(os.environ, PIP_NO_INDEX="1", PIP_FIND_LINKS=str(ctx.workspace)), check=True)
        interpreter = install.stdout.strip()
        self.assertTrue(Path(interpreter).is_relative_to(ctx.workspace))
        wheel.unlink()
        with patch("wf_composer.phase_quality._run", wraps=_run) as runs:
            self.assertEqual(_python_tool(ctx.workspace, "wf_probe_qa"), interpreter)
        self.assertFalse(any("pip" in call.args[1] for call in runs.call_args_list))
        self.assertEqual(_run(ctx.workspace, [interpreter, "-I", "-c",
                             "import wf_probe_qa;print(wf_probe_qa.token)"])["output"].strip(), "47")

    def test_noop_build_with_sandbox_failure_is_recoverable_error(self):
        for args in [["init", "-q"], ["-c", "user.name=Test", "-c", "user.email=t@invalid", "commit", "-qm", "base", "--allow-empty"]]:
            subprocess.run(["git", *args], cwd=self.ctx.workspace, check=True)
        self.ctx.replies.append("The workspace runtime was unavailable. No files were changed.")
        with self.assertRaisesRegex(RuntimeError, "could not write"):
            execute_quality(self.ctx, "Build")

    def test_change_classification_uses_only_paths_changed_in_this_build(self):
        ctx = self.ctx
        for args in [["init", "-q"], ["-c", "user.name=Test", "-c", "user.email=test@invalid", "commit", "-qm", "base", "--allow-empty"]]:
            subprocess.run(["git", *args], cwd=ctx.workspace, check=True)
        (ctx.workspace / "older.txt").write_text("other story")
        calls = []
        def change(prompt, role="executor", writable=False, *, stage=None):
            calls.append(prompt)
            if writable:
                (ctx.workspace / "new.txt").write_text("optional contract field")
                return "implemented"
            return '{"core_changed":false,"contract_changed":true}'
        ctx.call = change
        result = execute_quality(ctx, "Build")
        self.assertEqual(result["changed_paths"], ["new.txt"])
        self.assertTrue(result["contract_changed"])
        self.assertNotIn("older.txt", calls[-1])


if __name__ == "__main__":
    unittest.main()
