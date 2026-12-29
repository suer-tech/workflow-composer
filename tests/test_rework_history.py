"""Reproduce the loss of context around a multi-phase correction with scripted agents."""

import json
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_transition_context
from test_pipeline_quality import Context

from wf_composer import factory_followups, projects, review_routing, verify_routing
from wf_composer.config import PHASES
from wf_composer.journal_tools import assignment, permissions
from wf_composer.model_context import assemble, part
from wf_composer.phase_quality import execute_quality
from wf_composer.pipeline import Engine
from wf_composer.settings import effective_prompts
from wf_composer.story_journal import query

case = test_transition_context.case


@pytest.mark.parametrize("pi", [False, True])
@pytest.mark.parametrize("role", [None, "judge", "test_completeness", "adversarial"])
def test_history_in_every_role_even_with_custom_instructions(pi, role):
    gate = role == "judge"
    pieces = [part("Инструкция роли", "Project", "Custom instructions")]
    if gate:
        pieces.append(part("Результат фазы", "Composer", "Result"))
    body = assemble(pieces, {}, role)
    defaults = effective_prompts({})
    for phase in PHASES:
        ctx = SimpleNamespace(
            sid="A",
            item={"revision_of": "earlier"},
            state={
                "results": [
                    {"phase": "verify", "story_id": "A", "outcome": "rejected"},
                    {"phase": "verify", "story_id": "A", "outcome": "rejected"},
                    {"phase": "other-story", "story_id": "B", "outcome": "rejected"},
                ]
            },
        )
        tools = permissions(
            {}, phase, "gate" if gate else phase, body.assembly["recipient"]
        )
        result = assignment(body, tools, pi=pi, ctx=ctx)
        assert (
            "историю исправлений"
            in defaults[phase]["reviewer" if role else "executor"]["text"]
        )
        assert result.count("Custom instructions") == 1
        assert "without phase or attempt_id" in result and "prior fixes" in result
        assert "architectural change" in result and "practical impact" in result
        assert (
            "Independently verify" if role else "keep or change the approach"
        ) in result
        assert "other-story" not in result and '"verify": 2' in result
        assert ("story_tool" in result) != pi
        if gate:
            assert result.parts[-1]["label"] == "Результат фазы"
        assert [p["label"] for p in result.parts] == [
            r["label"] for r in result.assembly["rows"]
        ]


def test_fresh_independent_review_is_alerted_without_copying_stale_feedback():
    body = assemble([part("Проверка", "Review", "Check")], {}, "correctness")
    ctx = SimpleNamespace(
        sid="A",
        item={},
        state={
            "results": [
                {"phase": "build", "story_id": "B", "outcome": "rejected"},
            ]
        },
    )
    tools = ("story_overview", "story_read")
    assert "On any return" in assignment(body, tools, pi=True, ctx=ctx)
    ctx.state["results"].append(
        {
            "phase": "verify",
            "story_id": "A",
            "outcome": "rejected",
            "feedback": "old diagnosis",
        }
    )
    prompt = assignment(body, tools, pi=True, ctx=ctx)
    assert "Before acting or judging" in prompt and '"verify": 1' in prompt
    assert "old diagnosis" not in prompt


def test_history_respects_disabled_readers_and_writers():
    body = assemble([part("Задание", "Build", "Fix")], {}, None)
    for tools in [
        (),
        ("story_note",),
        ("story_search",),
        ("story_overview", "story_read"),
    ]:
        p = assignment(body, tools, pi=False, rework=True)
        for name in ("story_overview", "story_search", "story_read", "story_note"):
            assert (name in p) == (name in tools)
        assert ("Journal reading is disabled" in p) == (
            not set(tools).difference({"story_note"})
        )


@pytest.mark.parametrize(
    "choose", [verify_routing.destinations, review_routing.choices_for]
)
def test_enabled_architect_is_available_even_if_enrich_skipped_it(choose):
    phases = ["build", "verify", "review"]
    assert "architect" not in choose(phases, {"build"})
    assert "architect" in choose(["architect", *phases], {"build"})


@pytest.mark.parametrize(
    ("map_enabled", "built_story", "editable"),
    [
        (True, "B", True),
        (False, "A", True),
        (True, "A", False),
    ],
)
def test_map_owner_depends_on_this_story_and_enabled_stage(
    tmp_path, map_enabled, built_story, editable
):
    ctx = Context(tmp_path)
    ctx.sid = "A"
    ctx.phase = "test_first"
    ctx.config["phases"]["verify"]["settings"]["update_map"] = map_enabled
    ctx.state = {
        "phases": ["test_first", "build", "verify"],
        "results": [{"phase": "build", "story_id": built_story}],
    }
    ctx.item = {"return_from": "plan"}
    ctx.data["before_tests"] = {}
    original = "flowchart TD\nA --> B"
    revised = original + "\nB --> C"
    ctx.files.update({"test_paths.md": original, "test_design.md": "Existing design"})
    ctx.previous = {"result": {}, "files": ctx.files.copy()}
    ctx.replies.append("Regression\n```mermaid\n" + revised + "\n```")
    (tmp_path / "test_changes.py").write_text("def test_changes(): assert True")
    result = execute_quality(ctx, "Test-First")
    assert result["test_paths.md"] == (revised if editable else original)
    assert revised not in result["text"] and "Regression" in result["text"]


def test_architect_escalation_keeps_full_verified_map_after_restart(case):
    case.enable("architect", "plan", "test_first", "build", "verify")
    phases = case.cfg["phases"]
    phases["test_first"]["settings"]["cfg"] = True
    phases["build"]["settings"]["max_corrections"] = 0
    phases["verify"]["settings"].update(
        update_map=True, checks=["lint"], post_code=False
    )
    phases["architect"]["gate"].update(mode="agent", reviewers=["judge"])
    original = "flowchart TD\nA --> B"
    full = original + "".join(f"\nB --> N{i}" for i in range(235))
    fragment = "flowchart TD\nA --> Detail"
    decisions = iter(["build", "review"])
    diagrams = iter([full, full + "\nB --> Detail"])
    prompts = {
        "design": [],
        "judge": [],
        "tests": [],
        "build": [],
        "map": [],
        "verify": [],
    }

    def agent(**kwargs):
        p = kwargs["prompt"]
        if "Assess this phase output" in p:
            prompts["judge"].append(p)
        elif "Produce a technical design" in p:
            prompts["design"].append(p)
        elif "Design tests for the story" in p:
            return {"status": "ok", "text": original}
        elif "Write runnable tests" in p:
            prompts["tests"].append(p)
            Path(kwargs["workspace"], "test_main.py").write_text(
                "def test_main(): assert True"
            )
            return {
                "status": "ok",
                "text": "New case"
                if len(prompts["tests"]) == 1
                else "Extra regression case\n```mermaid\n" + fragment + "\n```",
            }
        elif "Implement this story" in p:
            prompts["build"].append(p)
        elif "Достроить карту ветвлений." in p:
            prompts["map"].append(p)
            return {"status": "ok", "text": next(diagrams)}
        elif "Verify · анализ результатов" in p:
            prompts["verify"].append(p)
            return {
                "status": "ok",
                "text": json.dumps(
                    {"route": next(decisions), "reason": "Check the cause"}
                ),
            }
        return case.run_model(**kwargs)

    case.engine.runner = agent
    command = {
        "purpose": "lint",
        "language": "python",
        "argv": [sys.executable, "-c", "print(1)"],
    }
    rid = case.start(init_git=True, allow_empty_commit=True, commands=[command])
    waiting = case.wait(rid, "waiting", "correction_limit", timeout=90)
    case.engine = Engine(case.store, runner=agent)
    case.decide(rid, waiting, "architect")
    case.wait(rid, "done", timeout=90)
    for role in ("design", "judge"):
        initial, repeated = prompts[role]
        assert "operator selected Architect" not in initial
        assert (
            "operator selected Architect" in repeated and "Check the cause" in repeated
        )
    for key in ("tests", "build", "map"):
        assert full in prompts[key][1]
    assert "Extra regression case" in prompts["map"][1]
    assert fragment not in prompts["map"][1]
    assert "Полная карта хранится в test_paths.md" in prompts["map"][1]
    assert "Compare prior fixes" in prompts["tests"][1]
    assert (
        "регрессии" in prompts["verify"][0]
        and "блокировать завершение" in prompts["verify"][0]
    )
    history = query(case.store, rid, case.task["id"], {"name": "test_paths.md"})[
        "items"
    ]
    assert [(h["version"], h["phase"]) for h in history] == [
        (3, "verify"),
        (2, "verify"),
        (1, "test_first"),
    ]
    assert (
        query(
            case.store, rid, case.task["id"], {"action": "read", "id": history[0]["id"]}
        )["text"]
        == full + "\nB --> Detail"
    )


@pytest.mark.parametrize("judge", [True, False])
def test_standalone_follow_up_stays_unstarted_and_is_reused(case, judge):
    case.enable("build", "verify")
    phase = case.cfg["phases"]["verify"]
    phase["settings"].update(checks=["lint"], post_code=False)
    phase["gate"].update(
        mode="agent" if judge else "off", reviewers=["judge"] if judge else []
    )
    decisions = iter(["verify", "review"])
    proposal = {
        "key": "side-effect",
        "title": "Separate issue",
        "description": "Observed outside this Story",
    }

    def agent(**kwargs):
        if "Assess this phase output" in kwargs["prompt"]:
            assert judge and "Проверь каждое предложение follow_ups" in kwargs["prompt"]
            assert proposal["title"] in kwargs["prompt"]
            assert "существенности остаточных рисков" in kwargs["prompt"]
            return {
                "status": "ok",
                "text": json.dumps(
                    {
                        "verdict": "pass",
                        "feedback": "Verified",
                        "findings": False,
                        "follow_ups": [
                            {
                                "id": "f1",
                                "decision": "create",
                                "reason": "Independent defect",
                            }
                        ],
                    }
                ),
            }
        if "Verify · анализ результатов" in kwargs["prompt"]:
            assert "follow_ups" in kwargs["prompt"]
            return {
                "status": "ok",
                "text": json.dumps(
                    {
                        "route": next(decisions),
                        "reason": "test",
                        "follow_ups": [proposal],
                    }
                ),
            }
        return case.run_model(**kwargs)

    case.engine.runner = agent
    command = {
        "purpose": "lint",
        "language": "python",
        "argv": [sys.executable, "-c", "print(1)"],
    }
    rid = case.start(init_git=True, allow_empty_commit=True, commands=[command])
    case.wait(rid, "done", timeout=90)
    actions = [
        e["payload"] for e in case.engine.events(rid) if e["kind"] == "follow_up"
    ]
    assert [a["status"] for a in actions] == ["created", "existing"]
    child = projects.get_task(case.store, actions[0]["task_id"])
    assert child["id"] == actions[1]["task_id"]
    assert ("Заключение судьи" in child["prompt"]) == judge
    with closing(case.store.connect()) as db:
        assert not db.execute(
            "SELECT 1 FROM runs WHERE task_id=?", (child["id"],)
        ).fetchone()
        factory_followups.attach_project_source(db, child)
    assert child["followup_key"] and child["parent_task_id"] == case.task["id"]
