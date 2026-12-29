import concurrent.futures
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest

from wf_composer.projects import (
    create_task, default_scaffold, get_project, get_task, list_commands, list_projects, list_tasks,
    open_project, set_command,
)
from wf_composer.store import Store


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "store.sqlite"
        self.store = Store(self.db)

    def test_import_reopen_and_consent(self):
        root = self.root / "my app"
        root.mkdir()
        (root / "source.txt").write_bytes(b"source")
        first = open_project(self.store, root, key="ACME", name="My app")
        defaults = default_scaffold(first)
        self.assertEqual(set(defaults), {".wf-composer/config.json", ".wf-composer/glossary.md"})
        for name, content in defaults.items():
            self.assertEqual((root / name).read_bytes(), content)
        self.assertTrue(first["needs_git_init"])
        self.assertFalse((root / ".git").exists())
        service = root / ".wf-composer"
        self.assertTrue((service / "kb").is_dir())
        for item in ["glossary.md", "config.json"]:
            (service / item).write_bytes(b"user-edited")
        saved = create_task(self.store, first["id"], "  Починить ошибку!\n")
        again = open_project(Store(self.db), root / "." / ".." / root.name,
                             key="CHANGED", init_git=True)
        self.assertTrue(again["git_initialized"])
        self.assertFalse(again["needs_git_init"])
        self.assertEqual(list_projects(self.store), [again])
        self.assertEqual(get_project(self.store, first["id"]), again)
        self.assertEqual(first["key"], again["key"])
        for item in ["glossary.md", "config.json"]:
            self.assertEqual((service / item).read_bytes(), b"user-edited")
        self.assertEqual((root / "source.txt").read_bytes(), b"source")
        self.assertEqual(saved, get_task(Store(self.db), saved["id"]))
        self.assertEqual(saved["prompt"], "  Починить ошибку!\n")
        self.assertEqual(saved["id"], "ACME-1-починить-ошибку")
        subprocess.run(["git", "-C", str(root), "status", "--porcelain"],
                       check=True, capture_output=True)

    def test_concurrent_reopen_and_numbering(self):
        root = self.root / "fresh"
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            projects = list(pool.map(lambda _: open_project(self.store, root), range(12)))
            self.assertEqual(len({p["id"] for p in projects}), 1)
            project_id = projects[0]["id"]
            tasks = list(pool.map(lambda _: create_task(self.store, project_id, "Same"),
                                  range(24)))
        self.assertEqual(len({task["id"] for task in tasks}), 24)
        self.assertEqual([task["number"] for task in list_tasks(self.store, project_id)],
                         list(range(1, 25)))

    def test_failed_insert_leaves_next_number_available(self):
        project = open_project(self.store, self.root / "project", key="APP")
        with self.store.transaction() as conn:
            conn.execute("""CREATE TRIGGER reject_prompt BEFORE INSERT ON tasks
                            WHEN NEW.prompt='reject'
                            BEGIN SELECT RAISE(ABORT, 'rejected'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            create_task(self.store, project["id"], "reject")
        task = create_task(self.store, project["id"], "valid", slug="short name")
        self.assertEqual(task["id"], "APP-1-short-name")

    def test_commands_persist_per_project_and_language(self):
        first = open_project(self.store, self.root / "one" / "app")
        other = open_project(self.store, self.root / "two" / "app")
        self.assertNotEqual(first["key"], other["key"])
        with self.assertRaises(ValueError):
            open_project(self.store, self.root / "third", key=first["key"])
        python = ["python", "-m", "unittest"]
        set_command(self.store, first["id"], "python", "test", python)
        js = set_command(self.store, first["id"], "js", "test", ["node", "--test"])
        second = set_command(self.store, other["id"], "python", "test", ["other"])
        changed = set_command(self.store, first["id"], "python", "test",
                              ["python", "name with spaces", "", "&"])
        for bad in ["python test", [], [""], [3], ["ok", "nul\0arg"]]:
            with self.assertRaises(ValueError):
                set_command(self.store, first["id"], "python", "test", bad)
        self.assertEqual(list_commands(Store(self.db), first["id"]), [js, changed])
        self.assertEqual(list_commands(Store(self.db), other["id"]), [second])

    def test_nested_directory_requires_own_git_consent(self):
        parent = self.root / "parent"
        open_project(self.store, parent, init_git=True)
        child = open_project(self.store, parent / "child")
        self.assertTrue(child["needs_git_init"])
        self.assertFalse((parent / "child" / ".git").exists())

    def test_linked_scaffold_cannot_write_into_another_project(self):
        outside = self.root / "outside"
        outside.mkdir()
        root = self.root / "linked"
        root.mkdir()
        try:
            (root / ".wf-composer").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("directory symlinks unavailable")
        with self.assertRaises(ValueError):
            open_project(self.store, root)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(list_projects(self.store), [])

    def test_timezone_validation_and_preservation(self):
        self.assertEqual(open_project(self.store, self.root / "system-zone")["timezone"], "")
        root = self.root / "zoned"
        with self.assertRaises(ValueError):
            open_project(self.store, root, timezone="Missing/Zone")
        self.assertEqual(len(list_projects(self.store)), 1)
        project = open_project(self.store, root, timezone="Asia/Yekaterinburg")
        self.assertEqual(open_project(self.store, root)["timezone"], project["timezone"])

    def test_invalid_git_metadata_is_preserved(self):
        root = self.root / "broken"
        root.mkdir()
        (root / ".git").write_text("invalid", encoding="utf-8")
        with self.assertRaises(ValueError):
            open_project(self.store, root, init_git=True)
        self.assertEqual((root / ".git").read_text(encoding="utf-8"), "invalid")
        self.assertEqual(list_projects(self.store), [])

    def test_removed_project_does_not_hide_other_projects(self):
        missing = open_project(self.store, self.root / "missing")
        other = open_project(self.store, self.root / "other", init_git=True)
        Path(missing["path"]).rename(self.root / "elsewhere")
        unavailable, available = list_projects(self.store)
        self.assertEqual(unavailable["id"], missing["id"])
        self.assertFalse(unavailable["available"])
        self.assertFalse(unavailable["needs_git_init"])
        self.assertEqual(available, other)
        self.assertEqual(get_project(self.store, missing["id"]), unavailable)

    def test_registered_command_returns_real_exit_code_in_task_worktree(self):
        from sys import executable
        from types import SimpleNamespace
        from wf_composer.git_ops import prepare_worktree
        from wf_composer.phase_quality import execute_quality

        project = open_project(self.store, self.root / "project", init_git=True)
        task = create_task(self.store, project["id"], "Run checks")
        binding = prepare_worktree(self.store, task["id"], allow_empty_commit=True)
        set_command(self.store, project["id"], "python", "test",
                    [executable, "-c", "import os,sys; print(os.getcwd()); sys.exit(7)"])
        artifacts = {}
        context = SimpleNamespace(
            config={"phases": {"verify": {"settings": {
                "post_code": False, "language": "python", "checks": ["test"]}}}},
            commands=list_commands(self.store, project["id"]),
            workspace=Path(binding["worktree"]),
            artifact=artifacts.__setitem__, data={},
        )
        verified = execute_quality(context, "Verify")
        self.assertTrue(verified["observations"])
        self.assertEqual(verified["checks"][0]["exit_code"], 7)
        self.assertEqual(Path(verified["checks"][0]["output"].strip()), context.workspace)
        self.assertIn("verify.json", artifacts)
