import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from wf_composer import git_ops, projects
from wf_composer.store import Store


def git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
         "-C", str(root), *args], stderr=subprocess.PIPE,
    ).decode().strip()


class ParallelProjectsTest(unittest.TestCase):
    def test_two_parallel_builds_remain_pinned_after_advancing_main(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp, "project")
            store = Store(Path(temp, "state", "db.sqlite"))
            project = projects.open_project(store, root, key="AC", init_git=True)
            (root / "app.txt").write_bytes(b"version one\n")
            git(root, "add", "app.txt")
            git(root, "commit", "-m", "initial")
            base = git(root, "rev-parse", "HEAD")
            tasks = [projects.create_task(store, project["id"], "same prompt")["id"]
                     for _ in range(2)]
            with ThreadPoolExecutor(2) as pool:
                worktrees = list(pool.map(lambda task: git_ops.prepare_worktree(
                    store, task, run_id="run-" + task), tasks))
            first = Path(worktrees[0]["worktree"])
            second = Path(worktrees[1]["worktree"])
            self.assertNotEqual(first, second)
            self.assertNotEqual(worktrees[0]["branch"], worktrees[1]["branch"])
            (root / "base-only").write_bytes(b"main only")
            git(root, "add", "base-only")
            git(root, "commit", "-m", "advance main")
            (first / "app.txt").write_bytes(b"task one\n")
            git(first, "commit", "-am", "change code")
            self.assertEqual((second / "app.txt").read_bytes().strip(), b"version one")
            self.assertEqual((root / "app.txt").read_bytes().strip(), b"version one")
            reopened = Store(store.db_path)
            self.assertEqual([task["id"] for task in projects.list_tasks(reopened, project["id"])], tasks)
            change = git_ops.task_diff(reopened, tasks[0])
            self.assertEqual(change["base_sha"], base)
            self.assertEqual(change["files"], ["app.txt"])
            self.assertIn("-version one", change["diff"])
            self.assertIn("+task one", change["diff"])
            self.assertTrue(git_ops.task_diff(reopened, tasks[1])["empty"])
