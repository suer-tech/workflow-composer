import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

from wf_composer.phase_hook import pre_commit_signal


class GitReviewHookTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="repo with spaces ")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.logs = []
        self.ctx = SimpleNamespace(workspace=self.root, run_id="run", sid="story-$", item={"id": "round"},
                                   data={}, config={"completion": {"auto_commit": True}},
                                   checkpoint=lambda *args: self.logs.append(args))
        self.git("init", "-q")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, check=True)

    def test_existing_hook_runs_once_on_replay_and_settings_stay_intact(self):
        original = self.root / "my hooks"
        original.mkdir()
        self.git("config", "core.hooksPath", "my hooks")
        hook = original / "pre-commit"
        hook.write_bytes(b'#!/bin/sh\necho called >> count\n')
        hook.chmod(0o700)
        self.assertTrue(pre_commit_signal(self.ctx), self.logs)
        self.assertTrue(pre_commit_signal(self.ctx))
        self.assertEqual((self.root / "count").read_text().splitlines(), ["called"])
        self.assertEqual(self.git("config", "core.hooksPath").stdout.strip(), b"my hooks")
        self.assertEqual([entry[0] for entry in self.logs], ["pre_commit_started", "pre_commit_hook"])

    def test_failed_hook_does_not_issue_signal(self):
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.write_bytes(b'#!/bin/sh\necho refused >&2\nexit 1\n')
        hook.chmod(0o700)
        self.assertFalse(pre_commit_signal(self.ctx))
        self.assertIn("refused", self.logs[-1][1]["error"])

    def test_no_original_hook_and_disabled_autocommit(self):
        self.ctx.config["completion"]["auto_commit"] = False
        self.assertFalse(pre_commit_signal(self.ctx))
        self.assertFalse(self.logs)
        self.ctx.config["completion"]["auto_commit"] = True
        self.assertTrue(pre_commit_signal(self.ctx), self.logs)


if __name__ == "__main__":
    unittest.main()
