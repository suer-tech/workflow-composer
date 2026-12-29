"""Reconsider failed implementation strategies in the normal phase-gate flow."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
import test_transition_context
from test_route_reasoning import BASIS, references
from test_verify_routing import routes, state

from wf_composer import build_routing, route_reasoning
from wf_composer.pipeline import Engine

case = test_transition_context.case


def test_veto_returns_route_to_judge_before_any_transition():
    seen = []

    def review(ctx, result, reviewer, *, stage=None, focus=None):
        seen.append((reviewer, stage))
        if reviewer == "judge":
            assert "contract is wrong" in focus
            return {
                "verdict": "reject",
                "route": "architect",
                "feedback": "Revisit the contract",
            }
        if reviewer == "security" and result["proposed_return"]["route"] == "build":
            return {"verdict": "reject", "feedback": "contract is wrong"}
        return {"verdict": "pass", "feedback": "Agreed"}

    ctx = SimpleNamespace(
        config={"phases": {"build": {"gate": {"max_retries": 1}}}},
        engine=SimpleNamespace(_review_output=review),
        item={"reviews": []},
    )
    initial = {"verdict": "reject", "route": "build", "feedback": "Patch"}
    decision = build_routing.check_proposal(
        ctx, {}, initial, ["judge", "security", "correctness"]
    )
    assert decision["route"] == "architect"
    assert [role for role, _ in seen] == [
        "security",
        "correctness",
        "judge",
        "security",
        "correctness",
    ]
    assert "build_choice" not in ctx.item
    ctx.config["phases"]["build"]["gate"]["max_retries"] = 0
    with pytest.raises(ValueError, match="не согласовали"):
        build_routing.check_proposal(ctx, {}, initial, ["judge", "security"])
    assert "build_choice" not in ctx.item


def test_build_judge_sees_only_permitted_destinations_and_prior_returns_of_this_story():
    context = SimpleNamespace(
        phase="build",
        sid="S",
        state={"phases": ["enrich", "architect", "build"], "results": []},
    )
    rows = context.state["results"]
    rows.append({"story_id": "other", "phase": "build", "outcome": "rejected"})
    rows.append({"story_id": "S", "phase": "plan", "outcome": "rejected"})
    assert not build_routing.for_review(context, "judge", None)
    rows.append(
        {"story_id": "S", "phase": "verify", "outcome": "rejected", "attempt_id": "V1"}
    )
    assert not build_routing.for_review(context, "security", None)
    assert not build_routing.for_review(context, "judge", "classification")
    choices = build_routing.for_review(context, "judge", None)
    assert choices == ["build", "architect"]
    ask = route_reasoning.clarification(context, choices, reviewer=True)["clarify"]
    assert not ask(json.dumps({"verdict": "pass"}))
    for route in [None, "enrich", "review", "approve", "verify", []]:
        assert "route" in ask(
            json.dumps(dict(verdict="reject", route=route, feedback="F1", **BASIS))
        )
    rows.append({"story_id": None, "phase": "enrich", "outcome": "accepted"})
    assert build_routing.for_review(context, "judge", None) == [
        "build",
        "enrich",
        "architect",
    ]
    context.state["phases"] = ["build"]
    assert not build_routing.for_review(context, "judge", None)


def start(case, target, *, mode="agent", allowance=3, incomplete=False):
    case.enable("enrich", "architect", "build")
    cfg = case.cfg["phases"]
    cfg["enrich"]["settings"].update(briefing=False, code_research=True, use_kb=False)
    cfg["enrich"]["gate"]["mode"] = "off"
    cfg["architect"]["gate"]["mode"] = "off"
    cfg["build"]["gate"].update(mode=mode, reviewers=["judge"], max_retries=2)
    cfg["build"]["settings"]["max_corrections"] = allowance
    judges, requests = [], []
    second_session = str(uuid4())
    answers = iter(
        [
            {"verdict": "reject", "feedback": "Fix the unnormalized input"},
            *(
                [{"verdict": "reject", "feedback": "Still fails", "route": "verify"}]
                if incomplete
                else []
            ),
            {
                "verdict": "reject",
                "feedback": " ".join(BASIS.values()),
                "route": target,
            },
            {
                "verdict": "pass",
                "feedback": "Controls and regression tests confirm the fix",
            },
        ]
    )

    def runner(**kwargs):
        body = kwargs["prompt"]
        requests.append(body)
        if "Assess this phase output" in body or "Уточни обоснование перехода" in body:
            judges.append((body, kwargs["session_id"]))
            answer = next(answers)
            if "Проверяемая попытка · " in body:
                answer["reviewed_attempts"] = references(body)
            return {
                "text": json.dumps(answer),
                "status": "ok",
                "session_id": second_session
                if len(judges) == 2
                else kwargs["session_id"] or str(uuid4()),
            }
        return case.run_model(**kwargs)

    case.engine.runner = runner
    rid = case.start(init_git=True, allow_empty_commit=True)
    return rid, judges, requests, second_session


@pytest.mark.parametrize("target", ["enrich", "architect", "build"])
def test_repeated_rejection_acts_on_the_judges_choice(case, target):
    rid, judges, prompts, second_session = start(case, target, incomplete=True)
    case.wait(rid, "done", timeout=90)
    assert len(judges) == 4
    assert "При повторном отклонении этой Story" not in judges[0][0]
    assert "build, enrich, architect" in judges[1][0]
    assert "Уточни обоснование перехода" in judges[2][0]
    assert judges[2][1] == second_session
    assert routes(case, rid, "build") == [target]
    result = state(case, rid)
    builds = [r for r in result["results"] if r["phase"] == "build"]
    assert [r["outcome"] for r in builds] == ["rejected", "rejected", "accepted"]
    chosen = builds[1]["result"]["decision"]
    assert chosen["route"] == target and chosen["actor"] == "judge"
    assert chosen["reviewed_attempts"] == [builds[0]["attempt_id"]]
    assert builds[-1]["reviews"][0]["reviewed_attempts"] == [r["attempt_id"] for r in builds[:2]]
    assert "перепроверь первопричину" in judges[-1][0]
    assert "обоснуй принятие" in judges[-1][0]
    assert all(value in chosen["reason"] for value in BASIS.values())
    names = [r["phase"] for r in result["results"]]
    assert names[:4] == ["enrich", "architect", "build", "build"]
    assert names[4] == target
    assert all(
        value in prompts[prompts.index(judges[2][0]) + 1] for value in BASIS.values()
    )


@pytest.mark.parametrize("answer", ["accept", "reject"])
def test_build_rejection_does_not_skip_human_gate_or_approve_code(case, answer):
    rid, judges, *_ = start(case, "architect", mode="hybrid")
    paused = case.wait(rid, "waiting", "gate", timeout=90)
    proposal = paused["decision"]["details"]["result"]["decision"]
    assert proposal["route"] == "architect" and len(judges) == 2
    assert not routes(case, rid, "build")
    case.engine = Engine(case.store, runner=case.engine.runner)
    case.decide(rid, paused, answer)
    waiting = case.wait(rid, "waiting", "gate", timeout=90)
    assert "decision" not in waiting["decision"]["details"]["result"]
    assert routes(case, rid, "build") == [
        "architect" if answer == "accept" else "build"
    ]
    assert len(judges) == 3
    case.decide(rid, waiting, "accept")
    case.wait(rid, "done", timeout=90)
    assert len(judges) == 3


def test_build_escalation_obeys_existing_correction_allowance(case):
    rid, judges, *_ = start(case, "enrich", allowance=0)
    waiting = case.wait(rid, "waiting", "correction_limit", timeout=90)
    assert len(judges) == 2 and not routes(case, rid, "build")
    case.decide(rid, waiting, "architect")
    case.wait(rid, "done", timeout=90)
    assert routes(case, rid, "build") == ["architect"]
    entry = next(
        e["payload"] for e in case.engine.events(rid) if e["kind"] == "build_route"
    )
    assert entry["proposed_route"] == "enrich" and entry["actor"] == "human"
