import copy
import json
import unittest
from unittest.mock import Mock

from wf_composer.config import factory_preset
from wf_composer.router import route_config


class RouterTests(unittest.TestCase):
    def setUp(self):
        self.current = factory_preset("fast")
        self.original = copy.deepcopy(self.current)

    def propose(self, adapter):
        return route_config(adapter, prompt="Change a button", modules=["ui/button"],
                            current=self.current, workspace="test-project", model="selected")

    def test_preset_uses_prompt_and_modules_in_read_only_turn(self):
        adapter = Mock(return_value={"status": "ok", "text": json.dumps({
            "preset": "standard", "rationale": " Use SDD for the broader UI change. ",
        })})
        result = self.propose(adapter)
        kwargs = adapter.call_args.kwargs
        data = json.loads(kwargs["prompt"].split("\n", 1)[1])
        self.assertEqual((data["task"], data["affected_modules"]), ("Change a button", ["ui/button"]))
        self.assertFalse(kwargs["writable"])
        self.assertEqual(kwargs["model"], "selected")
        self.assertEqual(result["config"], factory_preset("standard"))
        self.assertEqual(result["rationale"], "Use SDD for the broader UI change.")
        self.assertEqual(self.current, self.original)

    def test_custom_graph_is_editable(self):
        custom = factory_preset("deep")
        custom["phases"]["plan"]["settings"]["engine"] = "speckit"
        result = self.propose(Mock(return_value={"status": "ok", "text": json.dumps(
            {"config": custom, "rationale": "Use the project's design process"})}))
        self.assertEqual(result["config"], custom)
        result["config"]["phases"]["plan"]["settings"]["engine"] = "openspec"
        self.assertEqual(self.current, self.original)

    def test_bad_output_never_changes_selection(self):
        wrong_order = copy.deepcopy(self.current)
        wrong_order["phases"] = dict(reversed(wrong_order["phases"].items()))
        replies = [
            "null", "Bad JSON",
            '{"preset":"deep","preset":"fast","rationale":"reason"}',
            json.dumps({"preset": "unknown", "rationale": "reason"}),
            json.dumps({"preset": "fast", "rationale": "  "}),
            json.dumps({"preset": "fast", "config": self.current, "rationale": "reason"}),
            json.dumps({"config": wrong_order, "rationale": "reason"}),
        ]
        for reply in replies:
            with self.subTest(reply=reply[:60]), self.assertRaises(ValueError):
                self.propose(Mock(return_value={"status": "ok", "text": reply}))
            self.assertEqual(self.current, self.original)
        with self.assertRaisesRegex(ValueError, "model unavailable"):
            self.propose(Mock(return_value={"status": "failed", "error": "model unavailable"}))
        self.assertEqual(self.current, self.original)

    def test_incomplete_adapter_result_preserves_selection(self):
        for result in (None, {}, {"status": "ok"}):
            with self.subTest(result=result), self.assertRaises(ValueError):
                self.propose(Mock(return_value=result))
            self.assertEqual(self.current, self.original)
