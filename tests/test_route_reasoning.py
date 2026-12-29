"""Reconsider returns without guessing diagnosis or direction from the model's prose."""

import json
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest
import test_transition_context
from test_verify_routing import routes

from wf_composer import review_routing, route_reasoning, verify_routing
from wf_composer.pi_runner import PiRunner
from wf_composer.pipeline import Engine

case = test_transition_context.case

BASIS = {
    "history": "F1 and F2 share the mistaken assumption that inputs were normalized.",
    "alternative": "An API redesign would not fix the upstream contract violation.",
    "next_step": "Check the unnormalized production trace and compare a valid input.",
}


def references(prompt):
    rows = json.loads(prompt.rsplit("Отклонённые попытки · ", 1)[-1].splitlines()[0])
    return [row["id"] for row in rows]


@pytest.mark.parametrize("role,route", [
    ("executor", "build"), ("executor", "review"), ("judge", "enrich"), ("judge", None),
])
def test_comparison_requires_real_attempts_from_this_story(role, route):
    results = [
        dict(phase="build", story_id="B", attempt_id="other", outcome="rejected"),
        dict(phase="build", story_id="A", attempt_id="b", outcome="rejected"),
        dict(phase="build", story_id="A", attempt_id="ok", outcome="accepted"),
        dict(phase="verify", story_id="A", attempt_id="v", outcome="rejected",
             result={"decision": {"route": "build", "reason": "Private details"}}),
    ]
    ctx = SimpleNamespace(sid="A", state={"results": results})
    prompt = route_reasoning.reference(ctx)
    assert references(prompt) == ["b", "v"] and "Private details" not in prompt
    reviewer = role == "judge"
    check = route_reasoning.clarification(ctx, ("build", "enrich", "review"), reviewer=reviewer)["clarify"]
    answer = {"route": route} if route else {}
    if reviewer:
        answer["verdict"] = "reject" if route else "pass"
    field = "feedback" if reviewer else "reason"
    assert field in check(json.dumps(dict(answer, reviewed_attempts=["b", "v"])))
    answer[field] = " ".join(BASIS.values())
    for bad in (["v"], ["b"], ["v", "v"], ["other", "v"], ["ok", "v"], [[], "v"], "bv"):
        assert "Уточни" in check(json.dumps(dict(answer, reviewed_attempts=bad)))
    assert not check(json.dumps(dict(answer, reviewed_attempts=["b", "v"])))


def test_task_gate_does_not_count_other_phases_or_stories():
    ctx = SimpleNamespace(sid=None, phase="plan", state={"results": [
        dict(phase="enrich", outcome="rejected", attempt_id="E"),
        dict(phase="plan", story_id="A", outcome="rejected", attempt_id="S"),
        dict(phase="plan", outcome="rejected", attempt_id="P"),
    ]})
    assert route_reasoning.previous(ctx) == ["P"]
    check = route_reasoning.clarification(ctx, (), reviewer=True, gate=True)["clarify"]
    assert "reviewed_attempt" in check('{"verdict":"reject","feedback":"F1"}')
    assert not check('{"verdict":"reject","reviewed_attempt":"P"}\nThe original criterion is still missing.')


@pytest.mark.parametrize(
    "choices", [verify_routing.destinations, review_routing.choices_for]
)
def test_only_available_phases_are_suggested(choices):
    phases = ["build", "verify", "review"]
    text = route_reasoning.instructions(choices(phases, set()))["text"]
    assert "Architect" not in text and "Enrich" not in text
    active = choices(["enrich", "architect", *phases], {"enrich"})
    text = route_reasoning.instructions(active)["text"]
    assert "Architect" in text and "Enrich" in text
    assert "диагноз" in text and "гипотез" in text


def test_reconsider_only_own_returns_and_keep_the_model_in_charge():
    ctx = SimpleNamespace(
        sid="A", state={"results": [{"story_id": "B", "outcome": "rejected"}]}
    )
    choices = {"enrich", "architect", "build", "verify", "human", "approve"}
    assert not route_reasoning.clarification(ctx, choices)
    ctx.state["results"].append(
        {"story_id": "A", "outcome": "rejected", "attempt_id": "prior"}
    )
    check = route_reasoning.clarification(ctx, choices)["clarify"]
    for route in ("approve", "human"):
        assert not check(json.dumps({"route": route, "reason": "Confirmed"}))
    for route in ("build", "architect", "enrich", "verify"):
        answer = {"route": route, "reason": "F1", "reviewed_attempt": "prior"}
        assert not check(json.dumps(answer))
        for field in ("reason", "reviewed_attempt"):
            for value in ("  ", [], None):
                assert field in check(json.dumps({**answer, field: value}))


@pytest.mark.parametrize(
    ("repeat_invalid", "pi"), [(False, False), (True, False), (False, True)]
)
def test_same_agent_clarifies_before_gate_and_retry_keeps_checks(
    case, repeat_invalid, pi, monkeypatch, tmp_path
):
    case.enable("build", "verify")
    cfg = case.cfg["phases"]["verify"]
    cfg["settings"].update(post_code=False, checks=["lint"])
    cfg["gate"].update(mode="agent", reviewers=["judge"])
    case.cfg["phases"]["build"]["settings"]["max_corrections"] = 3
    counts = case.root / "count"
    command = {
        "purpose": "lint",
        "language": "python",
        "argv": [sys.executable, "-c", f"open({str(counts)!r},'a').write('x')"],
    }
    prompts, sessions, gates = [], [], []
    second_sid = f"date_{uuid4()}.jsonl" if pi else str(uuid4())
    bad = {"route": "build", "reason": "Unresolved"}
    corrected = {"route": "build", "reason": " ".join(BASIS.values())}
    complete = {"route": "review", "reason": "Fixed"}
    decisions = iter(
        [bad, bad, *([bad] if repeat_invalid else []), corrected, complete]
    )

    def runner(**kwargs):
        prompt = kwargs["prompt"]
        if "Assess this phase output" in prompt:
            gates.append(prompt)
        if (
            "Verify · анализ результатов" in prompt
            or "Уточни обоснование перехода" in prompt
        ):
            prompts.append(prompt)
            sessions.append(kwargs["session_id"])
            sid = (
                second_sid
                if len(prompts) == 2
                else kwargs.get("session_id") or str(uuid4())
            )
            answer = next(decisions)
            if answer is not bad:
                answer = {**answer, "reviewed_attempts": references(prompt)}
            return {
                "status": "ok",
                "text": json.dumps(answer),
                "session_id": sid,
            }
        return case.run_model(**kwargs)

    if pi:
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        adapter = PiRunner(tmp_path)
        adapter.catalog = {"fixture": ["demo"]}
        adapter.default_model = "pi/fixture/demo"

        def respond(body, on_event):
            result = runner(**body)
            if result.get("session_id") != second_sid:
                result.pop("session_id", None)
            return result

        monkeypatch.setattr(adapter, "_invoke", respond)
        case.engine.runner = adapter
    else:
        case.engine.runner = runner
    rid = case.start(init_git=True, allow_empty_commit=True, commands=[command])
    if repeat_invalid:
        waiting = case.wait(rid, "waiting", "operation_failed", timeout=90)
        assert "Обоснование повторного перехода" in waiting["decision"]["prompt"]
        assert routes(case, rid) == ["build"] and len(gates) == 1
        assert counts.read_text() == "xx"
        case.engine = Engine(case.store, runner=runner)
        case.decide(rid, waiting, "retry")
    case.wait(rid, "done", timeout=90)
    assert routes(case, rid) == ["build", "build", "review"]
    assert counts.read_text() == "xxx"
    assert len(gates) == 3 and all(value in gates[1] for value in BASIS.values())
    assert sessions[2] == second_sid
    assert "Уточни обоснование перехода" in prompts[2]
    assert "Verify · анализ результатов" not in prompts[2]
    assert len(prompts) == 4 + int(repeat_invalid)
    assert any(
        "Implement this story" in c["prompt"] and BASIS["alternative"] in c["prompt"]
        for c in case.calls
    )


def test_arbiter_reject_has_to_compare_routes_and_use_feedback():
    ctx = SimpleNamespace(
        sid="A",
        state={
            "results": [{"story_id": "A", "outcome": "rejected", "attempt_id": "prior"}]
        },
    )
    check = route_reasoning.clarification(ctx, {"build", "approve"}, reviewer=True)[
        "clarify"
    ]
    answer = {"verdict": "reject", "feedback": "Faulty input", "route": "build"}
    assert "reviewed_attempt" in check(json.dumps(answer))
    assert not check(json.dumps({**answer, "reviewed_attempt": "prior"}))
    assert not check(
        json.dumps({"verdict": "pass", "feedback": "OK", "route": "approve"})
    )
    ctx.state["results"].append(
        {"story_id": "A", "outcome": "rejected", "attempt_id": "latest"}
    )
    check = route_reasoning.clarification(ctx, {"build", "approve"}, reviewer=True)[
        "clarify"
    ]
    passed = {
        "verdict": "pass",
        "route": "approve",
        "feedback": "Confirmed on controls",
    }
    assert "reviewed_attempt" in check(json.dumps(passed))
    assert "feedback" in check(
        json.dumps({**passed, "feedback": "", "reviewed_attempt": "latest"})
    )
    assert "reviewed_attempts" in check(json.dumps({**passed, "reviewed_attempt": "latest"}))
    assert not check(json.dumps({**passed, "reviewed_attempts": ["prior", "latest"]}))


@pytest.mark.parametrize("arbiter", [False, True])
def test_review_can_reconsider_in_same_session_before_restarting_build(case, arbiter):
    case.enable("build", "verify", "review")
    review = case.cfg["phases"]["review"]
    review["settings"].update(
        roles=["correctness"], clean_runs_required=1, adversarial=arbiter
    )
    review["gate"]["mode"] = "off"
    verify = case.cfg["phases"]["verify"]
    verify["settings"].update(post_code=False, checks=["lint"])
    verify["gate"]["mode"] = "off"
    verify_routes = iter(["build", "review"])
    sid = str(uuid4())
    authors = []

    def runner(**kwargs):
        prompt = kwargs["prompt"]
        if "Verify · анализ результатов" in prompt:
            result = {"route": next(verify_routes), "reason": "Control case"}
        elif "Review the current story changes" in prompt:
            result = {"verdict": "reject", "feedback": "Check the original symptom"}
        elif (
            "Challenge these findings" in prompt
            or "Review · анализ заключений" in prompt
        ):
            assert "reviewed_attempt" in prompt and "альтернативы" in prompt
            authors.append(kwargs["model"])
            result = {
                "route": "build",
                "reason": "Repeat",
                "feedback": "Repeat",
                "verdict": "reject",
            }
            return {"status": "ok", "text": json.dumps(result), "session_id": sid}
        elif "Уточни обоснование перехода" in prompt:
            assert kwargs["session_id"] == sid
            authors.append(kwargs["model"])
            result = {
                "route": "approve",
                "reason": "Control case passes",
                "feedback": "Control case passes",
                "verdict": "pass",
            }
        else:
            return case.run_model(**kwargs)
        return {"status": "ok", "text": json.dumps(result), "session_id": str(uuid4())}

    case.engine.runner = runner
    command = {
        "purpose": "lint",
        "language": "python",
        "argv": [sys.executable, "-c", "print(1)"],
    }
    rid = case.start(init_git=True, allow_empty_commit=True, commands=[command])
    case.wait(rid, "done", timeout=90)
    assert routes(case, rid, "review") == ["approve"]
    assert routes(case, rid) == ["build", "review"]
    assert len(authors) == 2 and authors[0] == authors[1]
    assert sum("Implement this story" in c["prompt"] for c in case.calls) == 2
