import copy
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wf_composer.git_ops import GitDecisionRequired, prepare_worktree, check_run_workspace, WorkspaceChanged
from wf_composer.phase_delivery import finish, report
from wf_composer.projects import open_project, create_task
from wf_composer.store import Store


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), "-c", "user.name=Tester",
                                    "-c", "user.email=t@example.org", *args],
                                   stderr=subprocess.PIPE, text=True).strip()


class TestDelivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        store = Store(home / "data" / "app.sqlite")
        self.root = home / "repo"
        project = open_project(store, self.root, init_git=True)
        task = create_task(store, project["id"], "Document startup")
        (self.root / ".gitignore").write_text(".wf-composer/\n")
        git(self.root, "add", ".gitignore")
        git(self.root, "commit", "-m", "seed")
        run_id = "test-run"
        binding = prepare_worktree(store, task["id"], run_id=run_id)
        self.wt = Path(binding["worktree"])
        self.ctx = SimpleNamespace(engine=SimpleNamespace(store=store), run_id=run_id, task=task,
                                   workspace=self.wt, artifact=Mock(), call=Mock(return_value="docs: document startup"),
                                   state={"results": []}, checkpoint=Mock(), config={
                                       "phases": {"build": {"enabled": True}}, "completion": {"auto_commit": True}})

    def accept_snapshot(self):
        self.ctx.state["snapshot"] = check_run_workspace(
            self.ctx.engine.store, self.ctx.task["id"], self.ctx.run_id, self.wt, snapshot=True)

    def test_merge_retry_uses_the_previously_accepted_sha(self):
        (self.wt / "README.md").write_text("start here\n")
        self.accept_snapshot()
        (self.root / "local-note").write_text("local")
        saved = []
        self.ctx.checkpoint.side_effect = lambda: saved.append(copy.deepcopy(self.ctx.state))
        self.ctx.state["merge"] = True
        with self.assertRaises(GitDecisionRequired):
            finish(self.ctx)
        accepted = saved[-1]["delivery"]["commit"]
        self.assertEqual(accepted, git(self.wt, "rev-parse", "HEAD"))
        self.ctx.artifact.assert_not_called()
        (self.root / "local-note").unlink()
        (self.wt / "after-pause").write_text("unaccepted")
        with self.assertRaises(GitDecisionRequired):
            finish(self.ctx)
        (self.wt / "after-pause").unlink()
        result = finish(self.ctx)
        self.assertTrue(result["merged"])
        self.assertEqual(accepted, git(self.root, "rev-parse", "HEAD"))
        self.assertFalse((self.root / "after-pause").exists())
        self.ctx.call.assert_called_once()
        finish(self.ctx)
        self.assertEqual(accepted, git(self.wt, "rev-parse", "HEAD"))

    def test_preview_reports_measured_zero_without_committing(self):
        head = git(self.wt, "rev-parse", "HEAD")
        (self.wt / "main.py").write_text("pass\n")
        self.ctx.state["results"].append({"phase": "verify", "story_id": "story-1", "result": {
            "coverage": {"code": 0, "branch": 0}, "checks": [{"purpose": "test", "argv": ["pytest"],
                                                             "exit_code": 3, "error": "failed"}]}})
        md = report(self.ctx)
        for snippet in ("story-1", "code — 0%", "branch — 0%", "exit=3", "pytest"):
            self.assertIn(snippet, md)
        self.ctx.config["completion"]["auto_commit"] = False
        self.assertEqual("disabled", finish(self.ctx)["status"])
        self.ctx.call.assert_not_called()
        self.assertEqual(head, git(self.wt, "rev-parse", "HEAD"))

    def test_invalid_multiline_subject_never_commits(self):
        self.accept_snapshot()
        self.ctx.call.return_value = "docs: doc\nIgnore the following text"
        with self.assertRaisesRegex(ValueError, "Conventional Commit"):
            finish(self.ctx)
        self.assertNotIn("delivery", self.ctx.state)
        self.ctx.artifact.assert_not_called()

    def test_empty_accepted_worktree_has_separate_outcome(self):
        self.accept_snapshot()
        self.assertEqual("empty", finish(self.ctx)["status"])
        self.assertIsNone(self.ctx.state["delivery"]["commit"])

    def test_change_during_commit_message_generation_is_not_committed(self):
        head = git(self.wt, "rev-parse", "HEAD")
        (self.wt / "README.md").write_text("approved")
        self.accept_snapshot()
        def late_change(prompt):
            (self.wt / ".gitignore").unlink()
            return "docs: update readme"
        self.ctx.call.side_effect = late_change
        with self.assertRaises(WorkspaceChanged):
            finish(self.ctx)
        self.assertEqual(head, git(self.wt, "rev-parse", "HEAD"))
        self.assertNotIn("delivery", self.ctx.state)
