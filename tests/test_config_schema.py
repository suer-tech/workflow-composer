import copy
import json
import math
import unittest
from importlib.resources import files

from wf_composer.config import PHASES, effective_phases, factory_preset, factory_presets, normalise_config
from wf_composer.model_context import model_parameters


class ConfigSchemaTest(unittest.TestCase):
    def test_per_recipient_model_parameters(self):
        config = factory_preset("standard")
        phase = config["phases"]["review"]
        phase["model_options"] = {
            "reviewer:security":{"thinking":"xhigh","session":"fresh","disabled_tools":["ls","project_diff"]},
            "gate:security":{"thinking":"medium","temperature":0,"timeout":20,"iterations":8}}
        self.assertEqual(normalise_config(config), config)
        for setting in ({"thinking":"unknown"},{"temperature":math.nan},{"temperature":True},
                        {"timeout":0},{"iterations":1.5},{"session":"all"},
                        {"disabled_tools":["shell"]},{"disabled_tools":["edit","edit"]},{"unknown":True}):
            with self.subTest(setting=setting), self.assertRaises(ValueError):
                phase["model_options"] = {"executor":setting}
                normalise_config(config)

    def test_import_and_pinned_runs_ignore_legacy_token_limits_for_every_recipient(self):
        config = factory_preset("deep")
        options = {"executor": {"thinking": "high", "disabled_tools": ["write"]},
                   "gate:judge": {"session": "fresh", "temperature": 0},
                   "reviewer:security": {"timeout": 30, "iterations": 9}}
        for phase in config["phases"].values():
            phase["model_options"] = {name: dict(value, max_tokens=800) for name, value in options.items()}
        normalized = normalise_config(config)
        for key, phase in normalized["phases"].items():
            self.assertEqual(phase["model_options"], options)
            for name, value in options.items():
                self.assertEqual(model_parameters(config, key, name, "pi/test/model"), value)
                self.assertNotIn("max_tokens", model_parameters(config, key, name, "codex"))
        self.assertEqual(normalise_config(normalized), normalized)
        self.assertEqual(config["phases"]["plan"]["model_options"]["executor"]["max_tokens"], 800)

    def test_browser_demo_presets_match_local_graphs(self):
        snapshot = files("wf_composer").joinpath("static", "demo-presets.json")
        self.assertEqual(json.loads(snapshot.read_text(encoding="utf-8")), factory_presets())

    def test_inspector_choices_survive_json_round_trip(self):
        cfg = factory_preset("standard")
        phases = cfg["phases"]
        phases["architect"]["gate"].update(mode="hybrid", model="design-judge")
        phases["build"]["settings"]["max_corrections"] = 0
        phases["verify"]["settings"].update(language="python", checks=["mutation", "coverage"])
        phases["approve"]["settings"].update(condition="any_trigger", triggers=["security", "contract"])
        phases["review"]["settings"].update(trigger="manual", roles=["test_completeness"],
                                            threshold_verdict="reject")
        for depth in ("short", "medium", "edge_cases"):
            for respondent in ("human", "ai_panel"):
                phases["enrich"]["settings"].update(depth=depth, respondent=respondent)
                for engine in ("plan.md", "bmad", "openspec", "speckit", "superpowers"):
                    with self.subTest(depth=depth, respondent=respondent, engine=engine):
                        phases["plan"]["settings"]["engine"] = engine
                        self.assertEqual(normalise_config(json.loads(json.dumps(cfg))), cfg)

    def test_factory_routes(self):
        presets = factory_presets()
        self.assertEqual(list(presets), ["fast", "standard", "deep", "review"])
        for name, config in presets.items():
            phases = config["phases"]
            self.assertEqual(tuple(phases), PHASES)
            self.assertEqual(normalise_config(json.loads(json.dumps(config))), config)
            self.assertEqual(phases["enrich"]["settings"]["respondent"], "human")
            self.assertEqual(phases["review"]["settings"]["clean_runs_required"], 1 if name == "review" else 2)
            self.assertEqual(phases["review"]["settings"]["trigger"], "immediate")
            self.assertTrue(config["completion"]["report"])
            if name == "review":
                self.assertEqual(effective_phases(config), ["review"])
                self.assertFalse(config["completion"]["auto_commit"])
            elif name != "deep":
                self.assertEqual(effective_phases(config), ["enrich", "plan", "build", "verify", "review"])
                self.assertEqual(phases["verify"]["settings"]["checks"], ["test", "lint"])
        fast, standard, deep = [presets[name]["phases"] for name in ("fast", "standard", "deep")]
        self.assertEqual(fast["enrich"]["settings"]["depth"], "adaptive")
        self.assertEqual(fast["plan"]["settings"]["engine"], "plan.md")
        self.assertEqual(standard["enrich"]["settings"]["depth"], "medium")
        self.assertTrue(standard["enrich"]["settings"]["code_research"])
        self.assertEqual(standard["plan"]["settings"]["engine"], "bmad")
        self.assertTrue(standard["verify"]["settings"]["post_code"])
        self.assertEqual(effective_phases(presets["deep"]), list(PHASES))
        self.assertEqual(deep["enrich"]["settings"]["depth"], "edge_cases")
        self.assertEqual(deep["plan"]["settings"]["engine"], "bmad")
        self.assertTrue(deep["architect"]["settings"]["mermaid"])
        self.assertEqual(deep["architect"]["gate"]["mode"], "hybrid")
        self.assertEqual(deep["architect"]["gate"]["human_condition"], "always")
        self.assertTrue(deep["test_first"]["settings"]["cfg"])
        self.assertFalse(deep["verify"]["settings"]["post_code"])
        self.assertEqual(set(deep["verify"]["settings"]["checks"]), {"test", "lint", "mutation", "sast", "complexity"})
        self.assertTrue(deep["review"]["settings"]["adversarial"])
        self.assertEqual(deep["approve"]["settings"], {"condition": "any_trigger", "triggers": ["ddd_core"]})

    def test_switching_build_keeps_review_available_and_preserves_settings(self):
        config = factory_preset("Deep Engineering")
        gate = config["phases"]["review"]["gate"]
        gate.update(mode="hybrid", reviewers=["judge", "auditor"], model="default",
                    reviewer_models={"auditor": "strong-model"}, max_retries=0)
        config["phases"]["build"]["enabled"] = False
        edited = normalise_config(config)
        self.assertEqual(effective_phases(edited), ["enrich", "architect", "plan", "test_first", "review"])
        edited["phases"]["build"]["enabled"] = True
        self.assertEqual(effective_phases(edited), list(PHASES))
        self.assertEqual(edited["phases"]["review"]["gate"], gate)
        edited["phases"]["review"]["gate"]["reviewer_models"].clear()
        self.assertEqual(gate["reviewer_models"], {"auditor": "strong-model"})

    def test_each_call_separates_nested_state(self):
        config = factory_preset("Fast Track")
        config["phases"]["plan"]["gate"]["reviewers"].append("second")
        self.assertEqual(factory_preset("fast")["phases"]["plan"]["gate"]["reviewers"], ["judge"])
        self.assertEqual(config["phases"]["enrich"]["gate"]["reviewers"], ["judge"])

    def test_disabled_all_and_sparse_form(self):
        graph = {"phases": {key: {"enabled": False} for key in PHASES}}
        original = copy.deepcopy(graph)
        self.assertEqual(effective_phases(graph), [])
        self.assertEqual(graph, original)
        self.assertEqual(normalise_config(graph)["preset_name"], "custom")

    def test_order_and_schema_integrity(self):
        for version in [0, 2, True, 1.0, "1"]:
            with self.subTest(version=version), self.assertRaises(ValueError):
                normalise_config(dict(factory_preset("fast"), schema_version=version))
        raw = factory_preset("fast")
        for keys in [PHASES[:-1], tuple(reversed(PHASES)), PHASES + ("report",)]:
            config = dict(raw, phases={k: {"enabled": False} for k in keys})
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                normalise_config(config)
        for name in ["auto", "custom", None, {}, ""]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                factory_preset(name)

    def test_invalid_values_rejected_even_when_phase_disabled(self):
        for path, invalid in [
            ("approve.enabled", 1), ("review.settings.trigger", ["immediate", "pre_commit"]),
            ("build.settings.max_corrections", -1), ("build.settings.max_corrections", True),
            ("review.settings.clean_runs_required", 0), ("enrich.gate.max_retries", 0.1),
            ("review.settings.thresholds.crap", math.nan), ("review.settings.thresholds.cognitive", math.inf),
            ("review.settings.thresholds.duplication", 101), ("review.settings.thresholds.cyclomatic", -1),
            ("verify.settings.checks", ["lint", "lint"]), ("verify.settings.checks", [{}]),
            ("plan.settings.engine", "unknown"), ("review.settings.coverage_target", 100),
            ("plan.model", " "), ("plan.model", "model\x00suffix"),
            ("plan.gate.reviewer_models", {"auditor": False}),
        ]:
            config = factory_preset("fast")
            node = config["phases"]
            *parents, field = path.split(".")
            for key in parents:
                node = node[key]
            node[field] = invalid
            before = copy.deepcopy(config)
            with self.subTest(path=path), self.assertRaises(ValueError):
                normalise_config(config)
            self.assertEqual(config, before)

    def test_agent_gate_needs_reviewers_and_report_always_runs(self):
        config = factory_preset("standard")
        gate = config["phases"]["plan"]["gate"]
        gate.update(mode="agent", reviewers=[])
        with self.assertRaisesRegex(ValueError, "reviewers"):
            normalise_config(config)
        gate["mode"] = "human"
        normalise_config(config)
        config["completion"]["report"] = False
        with self.assertRaisesRegex(ValueError, "report"):
            normalise_config(config)
