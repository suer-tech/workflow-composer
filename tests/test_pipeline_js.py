import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wf_composer.phase_quality import _execute_check
from wf_composer.projects import list_commands, open_project
from wf_composer.store import Store


class JavaScriptScannerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        store = Store(base / "composer.db")
        workspace = base / "js"
        workspace.mkdir()
        project = open_project(store, workspace)
        (workspace / "package.json").write_text("{}")
        self.ctx = SimpleNamespace(workspace=workspace, engine=SimpleNamespace(store=store),
                                   commands=[], data={}, task={"project_id": project["id"]},
                                   ask=Mock(return_value={"action": "register"}))

    def saved(self):
        return list_commands(self.ctx.engine.store, self.ctx.task["project_id"])

    def test_auto_register_scan_and_reuse_from_persisted_registry(self):
        ctx = self.ctx
        source = ctx.workspace / "app.mjs"
        source.write_text("// eval(x)\nconst config = {\n  rejectUnauthorized: false\n};")
        vendor = ctx.workspace / "node_modules"
        vendor.mkdir()
        (vendor / "library.js").write_text("eval(input)")
        first, = _execute_check(ctx, "sast", None)
        self.assertEqual(first["exit_code"], 1)
        self.assertEqual(json.loads(first["output"]), {
            "inspected_files": 1, "findings": [
                {"rule": "tls-verification-disabled", "line": 3, "path": "app.mjs"}]})
        ctx.ask.assert_called_once()
        details = ctx.ask.call_args.args[-1]
        self.assertEqual(details["language"], "javascript")
        self.assertEqual(details["argv"], first["argv"])
        ctx.commands = self.saved()
        self.assertEqual(len(ctx.commands), 1)
        ctx.data.clear()
        source.write_text("const label = 'eval(input)';\nconst config = {rejectUnauthorized: true};")
        clean, = _execute_check(ctx, "sast", "javascript")
        self.assertEqual(clean["exit_code"], 0)
        self.assertEqual(json.loads(clean["output"])["findings"], [])
        ctx.ask.assert_called_once()

    def test_reject_prevents_registration_and_execution(self):
        self.ctx.ask.return_value = {"action": "reject"}
        with patch("wf_composer.phase_quality._run") as run:
            with self.assertRaisesRegex(ValueError, "declined"):
                _execute_check(self.ctx, "sast", "JavaScript")
        run.assert_not_called()
        self.assertEqual(self.saved(), [])
        self.assertEqual(self.ctx.commands, [])

    def test_empty_manifest_project_reports_scanner_failure(self):
        record, = _execute_check(self.ctx, "sast", None)
        self.assertEqual(record["exit_code"], 2)
        self.assertIn("No JavaScript source files", record["output"])

    def test_many_findings_remain_readable_by_verify(self):
        (self.ctx.workspace / "large.js").write_text("eval(input);\n" * 2500)
        record, = _execute_check(self.ctx, "sast", None)
        self.assertEqual(record["exit_code"], 1)
        self.assertFalse(record["truncated"])
        report = json.loads(record["output"])
        self.assertGreater(report["omitted_findings"], 0)
        self.assertEqual(len(report["findings"]) + report["omitted_findings"], 2500)

    def test_nested_sources_without_manifest_are_scanned_without_execution(self):
        root = self.ctx.workspace
        (root / "package.json").unlink()
        src = root / "src"
        src.mkdir()
        (src / "index.cjs").write_text(
            "require('node:fs').writeFileSync('executed', 'yes');\n"
            "eval(input);\nnew Function(input);")
        result, = _execute_check(self.ctx, "sast", None)
        self.assertEqual(result["exit_code"], 1)
        self.assertEqual([item["rule"] for item in json.loads(result["output"])["findings"]],
                         ["dynamic-eval", "dynamic-function"])
        self.assertFalse((root / "executed").exists())


class JavaScriptVerifyTests(unittest.TestCase):
    def test_verify_waits_for_registration_then_reports_the_scanner_signal(self):
        import test_pipeline_engine as harness
        from wf_composer import git_ops

        case = harness.EngineTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.enable("build", "verify")
        case.cfg["phases"]["verify"]["settings"].update(language="auto", checks=["sast"])
        workspace = Path(case.project["path"])
        (workspace / "app.js").write_text("eval(input);")
        git_ops.initialize_repo(workspace)
        git_ops._git(workspace, "add", "app.js")
        git_ops._git(workspace, "commit", "-m", "Seed JavaScript project")
        rid = case.start()
        waiting = case.wait(rid, "waiting", "register_sast")
        self.assertEqual(waiting["decision"]["details"]["language"], "javascript")
        self.assertEqual(list_commands(case.store, case.project["id"]), [])
        case.decide(rid, waiting, "register")
        done = case.wait(rid, "done")
        artifact = next(a for a in done["artifacts"] if a["name"] == "verify.json")
        report = json.loads((Path(done["workspace"]) / artifact["path"]).read_text(encoding="utf-8"))
        signals = report["scanner_signals"]
        self.assertEqual(signals["count"], 1)
        saved = json.loads((Path(done["workspace"]) / signals["path"]).read_text(encoding="utf-8"))
        self.assertEqual(saved, [{"path": "app.js", "line": 1, "rule": "dynamic-eval"}])
        self.assertEqual(len(list_commands(case.store, case.project["id"])), 1)
