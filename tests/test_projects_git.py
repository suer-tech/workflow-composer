import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import tempfile
import unittest

from wf_composer import git_ops as ops
from wf_composer.projects import open_project, create_task
from wf_composer.store import Store


def git(path, *args):
    return subprocess.check_output(
        ["git", "-c", "user.name=Tester", "-c", "user.email=test@example.com",
         "-C", str(path), *args], stderr=subprocess.PIPE
    ).decode().strip()


class GitProjectsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        self.root = home / "repo"
        self.store = Store(home / "data" / "state.sqlite")
        self.project = open_project(self.store, self.root, key="TEST")
        self.task = create_task(self.store, self.project["id"], "Первая задача")["id"]

    def seed(self):
        ops.initialize_repo(self.root)
        (self.root / ".gitignore").write_text(".wf-composer/\n")
        for name in ("change.txt", "remove.txt"):
            (self.root / name).write_text("initial\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "seed")
        return git(self.root, "rev-parse", "HEAD")

    def test_explicit_decisions_and_empty_tree_preserve_index(self):
        self.assertFalse(ops.task_tree(self.store, self.task)["available"])
        with self.assertRaises(ops.GitDecisionRequired) as decision:
            ops.prepare_worktree(self.store, self.task)
        self.assertEqual(decision.exception.code, "init_git")
        self.assertFalse((self.root / ".git").exists())
        with self.assertRaises(ops.GitDecisionRequired) as decision:
            ops.prepare_worktree(self.store, self.task, init_git=True)
        self.assertEqual(decision.exception.code, "empty_commit")
        (self.root / "staged").write_text("first\n")
        git(self.root, "add", "staged")
        (self.root / "staged").write_text("second\n")
        (self.root / "new").write_text("untracked\n")
        index = (self.root / ".git" / "index").read_bytes()
        meta = ops.prepare_worktree(self.store, self.task, allow_empty_commit=True)
        self.assertEqual(index, (self.root / ".git" / "index").read_bytes())
        self.assertEqual("", git(self.root, "ls-tree", "HEAD"))
        self.assertEqual("first", git(self.root, "show", ":staged"))
        self.assertEqual("second\n", (self.root / "staged").read_text())
        self.assertEqual(meta["base_sha"], git(meta["worktree"], "rev-parse", "HEAD"))

    def test_run_isolation_and_recorded_diff(self):
        sha = self.seed()
        first = ops.prepare_worktree(self.store, self.task, run_id="first")
        wt = Path(first["worktree"])
        self.assertTrue(ops.task_diff(self.store, self.task)["empty"])
        git(self.root, "checkout", "-b", "next")
        (self.root / "base-only").write_text("other\n")
        git(self.root, "add", "base-only")
        git(self.root, "commit", "-m", "advance")
        second = ops.prepare_worktree(self.store, self.task, "next", run_id="second")
        self.assertNotEqual(first["base_sha"], second["base_sha"])
        self.assertNotEqual(first["worktree"], second["worktree"])
        self.assertEqual(first, ops.prepare_worktree(self.store, self.task, run_id="first"))
        (wt / "change.txt").write_text("updated\n")
        (wt / "remove.txt").unlink()
        (wt / "new name.txt").write_bytes(b"created\n")
        diff = ops.task_diff(self.store, self.task, run_id="first")
        self.assertEqual(["change.txt", "new name.txt", "remove.txt"], diff["files"])
        self.assertEqual(sha, diff["base_sha"])
        for line in ("+updated", "-initial", "+created"):
            self.assertIn(line, diff["diff"])
        self.assertTrue(ops.task_diff(self.store, self.task)["empty"])
        self.assertNotIn("base-only", ops.task_tree(self.store, self.task, run_id="first")["files"])
        self.assertIn("base-only", ops.task_tree(self.store, self.task)["files"])
        self.assertEqual("created\n", ops.task_file(self.store, self.task, "new name.txt", run_id="first")["content"])
        self.assertIn("-initial", ops.task_diff(self.store, self.task, "remove.txt", run_id="first")["diff"])

    def test_delivery_off_rework_commit_and_merge_retry(self):
        sha = self.seed()
        wt = Path(ops.prepare_worktree(self.store, self.task)["worktree"])
        (wt / "new").write_text("accepted")
        (wt / "remove.txt").unlink()
        for success, auto in [(False, True), (True, False)]:
            ops.finish_delivery(self.store, self.task, success=success, auto_commit=auto, merge=True)
            self.assertEqual(sha, git(wt, "rev-parse", "HEAD"))
        message = "fix(core): finish both stories"
        (self.root / "local-only").write_text("local")
        with self.assertRaises(ops.GitDecisionRequired) as decision:
            ops.finish_delivery(self.store, self.task, success=True, auto_commit=True, merge=True, message=message)
        self.assertEqual("merge_blocked", decision.exception.code)
        self.assertEqual(sha, git(self.root, "rev-parse", "HEAD"))
        self.assertEqual(message, git(wt, "log", "-1", "--format=%s"))
        (self.root / "local-only").unlink()
        result = ops.finish_delivery(self.store, self.task, success=True, auto_commit=True, merge=True)
        self.assertTrue(result["merged"])
        self.assertEqual(git(wt, "rev-parse", "HEAD"), result["commit"])
        self.assertEqual("2", git(wt, "rev-list", "--count", "HEAD"))
        self.assertEqual("accepted", (self.root / "new").read_text())
        self.assertFalse((self.root / "remove.txt").exists())

    def test_recover_published_commit_after_real_index_lock(self):
        base = self.seed()
        wt = Path(ops.prepare_worktree(self.store, self.task)["worktree"])
        (wt / "change.txt").write_text("new result")
        index = Path(git(wt, "rev-parse", "--path-format=absolute", "--git-path", "index"))
        lock = Path(str(index) + ".lock")
        lock.touch()
        with self.assertRaises(ValueError):
            ops.finish_delivery(self.store, self.task, success=True, auto_commit=True, merge=True)
        accepted = git(wt, "rev-parse", "HEAD")
        self.assertNotEqual(base, accepted)
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), base)
        lock.unlink()
        result = ops.finish_delivery(self.store, self.task, success=True, auto_commit=True, merge=True)
        self.assertEqual(result["commit"], accepted)
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), accepted)
        self.assertEqual(git(wt, "status", "--porcelain"), "")

    def test_file_replaced_by_directory_does_not_commit_ignored_children(self):
        self.seed()
        wt = Path(ops.prepare_worktree(self.store, self.task)["worktree"])
        (wt / ".gitignore").write_text(".wf-composer/\n.env\n")
        old = wt / "change.txt"
        old.unlink()
        old.mkdir()
        (old / ".env").write_text("ignored")
        (old / "public").write_text("public")
        result = ops.finish_delivery(self.store, self.task, success=True, auto_commit=True)
        files = git(wt, "ls-tree", "-r", "--name-only", result["commit"]).splitlines()
        self.assertIn("change.txt/public", files)
        self.assertNotIn("change.txt/.env", files)
        self.assertEqual(git(wt, "status", "--porcelain"), "")

    def test_conflict_leaves_both_worktrees_clean(self):
        self.seed()
        wt = Path(ops.prepare_worktree(self.store, self.task)["worktree"])
        (wt / "change.txt").write_text("task")
        (self.root / "change.txt").write_text("project")
        git(self.root, "commit", "-am", "base changed")
        base = git(self.root, "rev-parse", "HEAD")
        with self.assertRaises(ops.GitDecisionRequired) as decision:
            ops.finish_delivery(self.store, self.task, success=True, auto_commit=True, merge=True)
        self.assertEqual(decision.exception.code, "merge_conflict")
        self.assertEqual(base, git(self.root, "rev-parse", "HEAD"))
        self.assertEqual("task", (wt / "change.txt").read_text())
        self.assertEqual("", git(self.root, "status", "--porcelain"))
        self.assertEqual("", git(wt, "status", "--porcelain"))

    def test_merge_selected_unchecked_branch_preserves_project_index(self):
        source = self.seed()
        git(self.root, "branch", "release")
        wt = Path(ops.prepare_worktree(self.store, self.task, "release")["worktree"])
        (self.root / "staged").write_bytes(b"belongs to project")
        git(self.root, "add", "staged")
        index = (self.root / ".git/index").read_bytes()
        (wt / "feature").write_bytes(b"belongs to release")
        result = ops.finish_delivery(self.store, self.task, success=True, auto_commit=True, merge=True)
        self.assertTrue(result["merged"])
        self.assertEqual(result["commit"], git(self.root, "rev-parse", "release"))
        self.assertEqual(source, git(self.root, "rev-parse", "HEAD"))
        self.assertEqual(index, (self.root / ".git/index").read_bytes())

    def test_file_boundaries_and_stale_checkout(self):
        self.seed()
        wt = Path(ops.prepare_worktree(self.store, self.task)["worktree"])
        (wt / ".gitignore").write_text(".env\n")
        (wt / ".env").write_text("private")
        with self.assertRaises(FileNotFoundError):
            ops.task_file(self.store, self.task, ".env")
        for path in (".git", "../repo/change.txt", ".wf-composer/secret", "a:b", "/etc/passwd"):
            with self.assertRaises(ValueError):
                ops.task_file(self.store, self.task, path)
        os.link(self.store.db_path, wt / "db.txt")
        self.assertNotIn("db.txt", ops.task_tree(self.store, self.task)["files"])
        self.assertNotIn("db.txt", ops.task_diff(self.store, self.task)["files"])
        with self.assertRaises(ValueError):
            ops.task_file(self.store, self.task, "db.txt")
        before = git(wt, "rev-parse", "HEAD")
        with self.assertRaises(ops.GitDecisionRequired) as decision:
            ops.finish_delivery(self.store, self.task, success=True, auto_commit=True)
        self.assertEqual("delivery_blocked", decision.exception.code)
        self.assertEqual(before, git(wt, "rev-parse", "HEAD"))
        git(wt, "checkout", "--detach")
        with self.assertRaises(ops.GitDecisionRequired) as decision:
            ops.prepare_worktree(self.store, self.task)
        self.assertEqual("worktree_mismatch", decision.exception.code)

    def test_removed_from_index_compares_current_file_to_base(self):
        self.seed()
        wt = Path(ops.prepare_worktree(self.store, self.task)["worktree"])
        git(wt, "rm", "--cached", "change.txt")
        self.assertTrue(ops.task_diff(self.store, self.task)["empty"])
        (wt / "change.txt").write_text("replacement\n")
        patch = ops.task_diff(self.store, self.task, "change.txt")["diff"]
        self.assertIn("-initial", patch)
        self.assertIn("+replacement", patch)
        self.assertNotIn("new file mode", patch)

    def test_edited_scaffold_blocks_then_default_allows_concurrent_delivery(self):
        meta = ops.prepare_worktree(self.store, self.task, init_git=True, allow_empty_commit=True)
        wt = Path(meta["worktree"])
        (wt / "feature").write_text("one")
        glossary = self.root / ".wf-composer" / "glossary.md"
        original = glossary.read_bytes()
        glossary.write_bytes(original + b"domain terms")
        def finish():
            return ops.finish_delivery(self.store, self.task, success=True, auto_commit=True, merge=True)
        with self.assertRaises(ops.GitDecisionRequired) as decision:
            finish()
        self.assertEqual(decision.exception.code, "merge_blocked")
        glossary.write_bytes(original)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(finish) for _ in range(2)]
        results = [f.result() for f in futures]
        self.assertEqual(results[0], results[1])
        self.assertTrue(results[0]["merged"])
        self.assertEqual("2", git(wt, "rev-list", "--count", "HEAD"))
        self.assertEqual("one", (self.root / "feature").read_text())


if __name__ == "__main__":
    unittest.main()
