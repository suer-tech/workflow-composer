import json
from pathlib import Path
import tempfile
import unittest

from wf_composer.model_context import compose
from wf_composer.phase_content import (
    DECOMPOSITION_INSTRUCTION, STORY_RULES, execute_content, parse_hierarchy,
    proposal_prompt, propose_hierarchy,
)
from wf_composer.story_order import ordered


class Context:
    def __init__(self, path, phase, settings, responses=(), decisions=()):
        self.config = {"phases": {phase: {"settings": settings}}}
        self.workspace = Path(path)
        self.task = {"prompt": "Preserve the task ID across retries."}
        self.responses = iter(responses)
        self.decisions = iter(decisions)
        self.prompts = []
        self.requests = []
        self.files = {}

    def call(self, prompt, *, stage=None):
        self.prompts.append(prompt)
        return next(self.responses)

    def ask(self, kind, prompt, actions, details):
        self.requests.append((kind, prompt, actions, details))
        return next(self.decisions)

    def read(self, name):
        return self.files.get(name, "")

    def artifact(self, name, text):
        self.files[name] = text


class ContentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_no_interview_depth_forces_an_invented_question(self):
        for depth in ("short", "medium", "edge_cases", "adaptive"):
            with self.subTest(depth=depth):
                ctx = Context(self.root, "enrich", {"depth": depth, "respondent": "ai_panel",
                              "code_research": False}, ["[]"], [])
                execute_content(ctx, "enrich")
                self.assertEqual(len(ctx.prompts), 1)
                self.assertIn("Return []", ctx.prompts[0])
                self.assertFalse(ctx.requests)

    def test_deep_interview_reopens_unresolved_edge(self):
        questions = ['Concurrent edits?', 'Repeated submission?']
        responses = [json.dumps(questions), '["Which duplicate wins?"]', '[]']
        answers = [{"action": "answer", "args": {"answer": a}} for a in ["reject", "unsure", "first"]]
        ctx = Context(self.root, "enrich", {"depth": "edge_cases", "respondent": "human"}, responses, answers)
        execute_content(ctx, "enrich")
        self.assertEqual([r[1] for r in ctx.requests], questions + ["Which duplicate wins?"])
        self.assertIn("Which duplicate wins?\n\nfirst", ctx.files["context_pack.md"])
        self.assertIn("unsure", ctx.prompts[1])
        self.assertIn("Do not invent scenarios", ctx.prompts[1])

    def test_disabled_interview_keeps_glossary_and_research(self):
        metadata = self.root / ".wf-composer"
        metadata.mkdir()
        (metadata / "glossary.md").write_text("Order = sale")
        ctx = Context(self.root, "enrich", {"briefing": False, "respondent": "ai_panel",
                      "code_research": True, "use_glossary": True}, ["Researched context"])
        self.assertEqual(execute_content(ctx, "enrich"), "Researched context")
        self.assertEqual(len(ctx.prompts), 1)
        self.assertIn("Code Researcher", ctx.prompts[0])
        self.assertIn("Order = sale", ctx.prompts[0])
        self.assertIn(ctx.task["prompt"], ctx.prompts[0])
        self.assertEqual(ctx.requests, [])

    def test_medium_interview_accepts_only_the_material_questions(self):
        questions = ["Which format?", "Who approves?", "Which profile?", "Which version?"]
        answers = [{"action": "answer", "args": {"answer": "Confirmed"}} for _ in questions]
        ctx = Context(self.root, "enrich", {"depth": "medium", "respondent": "human"},
                      [json.dumps(questions)], answers)
        execute_content(ctx, "enrich")
        self.assertEqual([request[1] for request in ctx.requests], questions)

    def test_invalid_finite_interview_lengths_rejected_before_answers(self):
        for depth, count in (("short", 4), ("medium", 8), ("adaptive", 4)):
            with self.subTest(depth=depth, count=count):
                response = json.dumps([str(i) for i in range(count)])
                ctx = Context(self.root, "enrich", {"depth": depth, "respondent": "human"}, [response])
                with self.assertRaisesRegex(ValueError, "number of questions"):
                    execute_content(ctx, "enrich")
                self.assertEqual([], ctx.requests)

    def test_research_uses_project_rules_and_replaced_context(self):
        metadata = self.root / "project/.wf-composer"
        (metadata / "kb").mkdir(parents=True)
        (metadata / "glossary.md").write_text("Order = sale")
        (metadata / "kb/domain.md").write_text("No I/O in domain")
        settings = {"depth": "medium", "respondent": "ai_panel", "use_glossary": True,
                    "code_research": True, "use_kb": True, "enrichment": "human_edit"}
        questions = [f"Question {i}?" for i in range(5)]
        perspectives = ["Product vote", "Engineering vote", "Testing vote"]
        responses = [json.dumps(questions)] + perspectives + ["Consensus"] * 5 + ["Researched context"]
        decision = {"action": "edit", "args": {"text": "Curated rules and links"}}
        ctx = Context(self.root / "worktree", "enrich", settings, responses, [decision])
        ctx.project_root = metadata.parent
        self.assertEqual("Curated rules and links", execute_content(ctx, "enrich"))
        self.assertIn("Order = sale", ctx.prompts[0])
        for prompt in ctx.prompts[1:4]:
            self.assertTrue(all(q in prompt for q in questions))
        for prompt in ctx.prompts[4:9]:
            self.assertTrue(all(vote in prompt for vote in perspectives))
        self.assertIn("No I/O in domain", ctx.prompts[-1])
        self.assertEqual(["context_edit"], [q[0] for q in ctx.requests])
        self.assertEqual("Researched context", ctx.requests[0][3]["text"])
        self.assertEqual("Curated rules and links", ctx.files["context_pack.md"])

    def test_architect_mermaid_and_rules(self):
        kb = self.root / ".wf-composer/kb"
        kb.mkdir(parents=True)
        (kb / "architecture.md").write_text("immutable IDs")
        for design, valid in (("no diagrams", False), ("```mermaid\n\n```", False),
                              ("```mermaid\nflowchart LR\nA-->B\n```", True)):
            ctx = Context(self.root, "architect", {"mermaid": True, "use_kb": True}, [design])
            with self.subTest(design=design):
                if valid:
                    self.assertEqual(design, execute_content(ctx, "architect"))
                    self.assertNotIn("immutable IDs", ctx.prompts[0])
                    self.assertIn("read_knowledge",ctx.prompts[0])
                else:
                    with self.assertRaisesRegex(ValueError, "Mermaid"):
                        execute_content(ctx, "architect")
                    self.assertNotIn("architecture.md", ctx.files)

    def test_each_planner_receives_distinct_method_and_accepted_inputs(self):
        for engine, method in [("plan.md", "ordered changes"), ("bmad", "user stories"),
                               ("openspec", "spec deltas"), ("speckit", "constitution"),
                               ("superpowers", "bite-sized tasks")]:
            with self.subTest(engine=engine):
                ctx = Context(self.root, "plan", {"engine": engine}, ["# Working plan"])
                ctx.files.update({"context_pack.md": "runtime research", "architecture.md": "accepted design"})
                execute_content(ctx, "plan")
                for expected in [method, "runtime research", "accepted design", ctx.task["prompt"]]:
                    self.assertIn(expected, ctx.prompts[0])
                self.assertEqual("# Working plan", ctx.files["plan.md"])

    def test_proposal_preserves_ids_and_rejects_duplicate_story_in_other_epic(self):
        story = {"id": "3.1", "title": "Title", "description": "First task"}
        epic = {"id": "3", "title": "Epic", "description": "Goal", "stories": [story]}
        self.assertIn("original task", proposal_prompt({"prompt": "original task"}))
        self.assertEqual([epic], parse_hierarchy(json.dumps({"epics": [epic]})))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            parse_hierarchy(json.dumps([epic, dict(epic, id="4")]))

    def test_sizing_rules_only_apply_when_plan_will_generate_stories(self):
        for auto, existing in [(True, False), (False, False), (True, True)]:
            with self.subTest(auto=auto, existing=existing):
                settings = {"engine": "markdown", "auto_slice": auto}
                ctx = Context(self.root, "plan", settings, ["# Plan"])
                ctx.state = {"hierarchical": existing}
                execute_content(ctx, "plan")
                self.assertEqual(STORY_RULES in ctx.prompts[0], auto and not existing)
                self.assertNotIn(DECOMPOSITION_INSTRUCTION, ctx.prompts[0])

    def test_standalone_and_automatic_decomposition_share_one_contract(self):
        ctx = Context(self.root, "plan", {"auto_slice": True})
        ctx.config["phases"]["plan"]["model"] = "mock"
        ctx.files["plan.md"] = "AC-28: compare the pilot before expanding, then compare all routes."

        def story(key, deps, approval=False):
            return dict(id=key, title=key, description="Scope\nCheck AC-28",
                        depends_on=deps, requires_approval=approval)

        # A checkpoint in a later Epic must run before the expansion in the first Epic.
        tree = [
            dict(id="E1", title="Routes", description="Extraction",
                 stories=[story("S05", []), story("S09", ["S13a"])]),
            dict(id="E2", title="Acceptance", description="Validation",
                 stories=[story("S13a", ["S05"]), story("S13b", ["S09"]),
                          story("S14", ["S13b"], True)]),
        ]
        ctx.responses = iter([json.dumps({"epics": tree})])
        parsed = propose_hierarchy(ctx)
        self.assertEqual(parsed, tree)
        self.assertEqual([s["id"] for s in ordered(parsed)], ["S05", "S13a", "S09", "S13b", "S14"])
        self.assertEqual(len(ctx.prompts), 1)
        body, _ = compose(ctx.config, {}, "plan", ctx.task, None, {}, ctx.prompts[0])
        direct = proposal_prompt(ctx.task)
        for request in (body, direct):
            self.assertEqual(request.count(ctx.task["prompt"]), 1)
            self.assertEqual(request.count(DECOMPOSITION_INSTRUCTION), 1)
            for rule in ("one observable outcome", "minimal controlled case", "direct prerequisite",
                         "separate comparison", "different permissions", "requires_approval", "depends_on"):
                self.assertIn(rule, request)
        self.assertEqual(body.count(ctx.files["plan.md"]), 1)
        self.assertNotIn(ctx.files["plan.md"], direct)


if __name__ == "__main__":
    unittest.main()
