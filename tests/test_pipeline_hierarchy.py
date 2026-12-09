import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from wf_composer.engine_hierarchy import HierarchyConflict, HierarchyService
from wf_composer.projects import create_task, open_project
from wf_composer.store import Store


class HierarchyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Store(self.root / "store.sqlite")
        self.proj = open_project(self.store, self.root / "project", key="APP")
        self.task = create_task(self.store, self.proj["id"], "Maintain tab order")["id"]
        self.story = {"id": "st.1", "title": "Tab order", "description": "Navigate with Tab"}
        self.tree = [{"id": "ep.1", "title": "Navigation", "description": "Keyboard", "stories": [self.story]},
                     {"id": "ep.2", "title": "Modal", "description": "Dialog", "stories": []}]
        self.proposal = [self.tree[0]]
        self.runner = Mock(return_value={"status": "ok", "text": json.dumps({"epics": self.proposal})})
        self.service = HierarchyService(self.store, self.runner)

    def test_edit_move_accept_reopen(self):
        accepted = self.service.save(self.task, self.tree, revision=0)
        draft = self.service.propose(self.task, "executor-1", revision=accepted["revision"])
        self.assertIn("Maintain tab order", self.runner.call_args.kwargs["prompt"])
        self.assertEqual("executor-1", self.runner.call_args.kwargs["model"])
        self.assertFalse(self.runner.call_args.kwargs["writable"])
        self.assertEqual(self.tree, draft["accepted"])
        self.assertEqual(self.proposal, draft["draft"])
        moved = copy.deepcopy(self.tree)
        story = moved[0]["stories"].pop()
        story["title"] = "Dialog navigation"
        moved[1]["stories"].append(story)
        changes = self.service.save_draft(self.task, moved, revision=draft["revision"])
        self.assertEqual(self.tree, changes["accepted"])
        reopened = HierarchyService(self.store)
        final = reopened.accept(self.task, revision=changes["revision"])
        self.assertEqual(moved, final["accepted"])
        self.assertIsNone(final["draft"])
        self.assertEqual(final, self.service.get(self.task))

    def test_incomplete_edits_survive_failed_accept_and_discard(self):
        old = self.service.save(self.task, self.tree)
        incomplete = copy.deepcopy(self.tree)
        incomplete[0]["stories"].append({"id": "", "title": "", "description": ""})
        draft = self.service.save_draft(self.task, incomplete, revision=old["revision"])
        with self.assertRaisesRegex(ValueError, "Missing"):
            self.service.accept(self.task, revision=draft["revision"])
        self.assertEqual(draft, self.service.get(self.task))
        with self.assertRaises(HierarchyConflict):
            self.service.discard(self.task, revision=old["revision"])
        self.assertEqual(self.tree, self.service.discard(self.task, revision=draft["revision"])["accepted"])

    def test_concurrent_proposal_cannot_replace_newer_tree(self):
        def slow_proposal(**kwargs):
            self.service.save(self.task, self.tree)
            return {"status": "ok", "text": json.dumps(self.proposal)}
        self.runner.side_effect = slow_proposal
        with self.assertRaises(HierarchyConflict):
            self.service.propose(self.task)
        self.assertIsNone(self.service.get(self.task)["draft"])
        self.assertEqual(self.tree, self.service.get(self.task)["accepted"])

    def test_invalid_cli_result_preserves_revision(self):
        self.runner.return_value = {"status": "ok", "text": "not a tree"}
        before = self.service.get(self.task)
        with self.assertRaises(ValueError):
            self.service.propose(self.task)
        self.assertEqual(before, self.service.get(self.task))
        with self.assertRaises(KeyError):
            self.service.get("missing")
