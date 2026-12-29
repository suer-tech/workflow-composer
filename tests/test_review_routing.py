import json

import pytest

from wf_composer import review_routing


class Context:
    sid = "A"

    def __init__(self, answer=None, verify=None):
        self.item = {"phase": "review"}
        self.calls, self.artifacts, self.workspace_checks = [], {}, 0
        self.answer = answer
        self.state = {"phases": ["plan", "test_first", "build", "verify", "review"], "results": [
            {"phase": "plan", "story_id": None, "outcome": "accepted"},
            {"phase": "test_first", "story_id": "B", "outcome": "accepted"},
            {"phase": "verify", "story_id": "B", "result": {"scanner_signals": ["Other Story"]}},
        ]}
        if verify:
            self.state["results"].append({"phase": "verify", "story_id": self.sid, "result": verify})

    def artifact(self, name, text):
        self.artifacts[name] = text
        return "example/" + name

    def call(self, prompt, *, stage):
        assert stage == self.item["active_stage"] == "review_analysis"
        assert self.answer is not None, "Unexpected additional agent call"
        self.calls.append(prompt)
        return self.answer

    def check_workspace(self):
        self.workspace_checks += 1


def _vote(role, verdict="pass", **extra):
    return {"role": role, "verdict": verdict, "feedback": f"{role} {verdict}", **extra}


def test_repeated_pass_requires_justified_final_agent_decision():
    ctx = Context()
    ctx.state["results"].extend(
        dict(phase="build", story_id="A", outcome="rejected", attempt_id=aid) for aid in ("a1","a2"))
    def decide(prompt, *, stage, clarify, attempt_ref):
        assert stage=="review_analysis" and attempt_ref=="a2"
        assert "reviewed_attempt" in clarify('{"route":"approve","reason":"OK"}')
        final = '{"route":"approve","reviewed_attempts":["a1","a2"]}\nOriginal failure fixed, control cases pass, residual risk accepted.'
        assert not clarify(final)
        return final
    ctx.call = decide
    result = review_routing.analyze(ctx, {"judgments":[_vote("correctness"),_vote("security")]})
    assert result["decision"]["reviewed_attempt"]=="a2"
    assert result["decision"]["reviewed_attempts"] == ["a1", "a2"]
    assert "residual risk" in result["decision"]["reason"]


def test_review_phase_agent_can_choose_a_different_route_than_the_reviewer_category():
    verify = {"checks": [{"output": "raw log" * 100_000}],
              "evidence": {"checks": [{"exit_code": 1, "output": {"artifact": "test.log"}}]},
              "decision": {"route": "review", "reason": "unrelated test"}, "analysis": "unrelated test"}
    ctx = Context('{"route":"plan"}\nResolve the contradiction in the plan.', verify)
    review = {"judgments": [_vote("correctness", "reject", kind="environment"), _vote("security")],
              "kind": "environment", "defect": True}
    out = review_routing.analyze(ctx, review)
    assert out["decision"] == {"route": "plan", "reason": "Resolve the contradiction in the plan."}
    assert out["kind"] == "plan" and out["verdict"] == "reject" and out["defect"]
    assert out["feedback"] == out["decision"]["reason"]
    assert out["judgments"] == review["judgments"]
    assert ctx.workspace_checks == 2 and "active_stage" not in ctx.item
    assert json.loads(ctx.artifacts["review.json"]) == out
    prompt, = ctx.calls
    assert all(s in prompt for s in ("correctness reject", "security pass", "test.log", "unrelated test"))
    assert "raw log" not in prompt and "Other Story" not in prompt
    assert "test_first" not in review_routing.destinations(ctx)


@pytest.mark.parametrize(("votes", "route"), [
    ([_vote("correctness"), _vote("security")], "approve"),
    ([_vote("correctness", "reject"), _vote("adversarial", route="approve")], "approve"),
    ([_vote("security"), _vote("adversarial", "reject", route="verify")], "verify"),
    ([_vote("human")], "approve"),
])
def test_agreement_or_an_arbiter_route_needs_no_extra_agent_call(votes, route):
    ctx = Context()
    out = review_routing.analyze(ctx, {"judgments": votes})
    assert out["decision"]["route"] == route
    assert out["defect"] == (route != "approve")
    if route == "verify":
        assert out["kind"] == "evidence" and out["feedback"] == "adversarial reject"
    assert ctx.calls == []


@pytest.mark.parametrize("votes", [[], [_vote("correctness")], [_vote("correctness", "reject")]])
def test_unresolved_scanner_signals_are_assessed_by_the_agent(votes):
    ctx = Context('{"route":"approve","reason":"False positive on a fixture"}',
                  {"scanner_signals": ["example"], "checks": []})
    out = review_routing.analyze(ctx, {"judgments": votes})
    prompt, = ctx.calls
    assert "verify-signals.json" in prompt
    assert out["dismissed_security"] and not out["confirmed_security"]
    assert out["verdict"] == "pass" and not out["defect"]
    assert out["decision"]["reason"] == "False positive on a fixture"


@pytest.mark.parametrize("review", [
    {"judgments": [_vote("human", "reject")]},
    {"judgments": [_vote("human", "reject")], "revision": _vote("adversarial", route="approve")},
    {"judgments": [_vote("adversarial", route="approve")],
     "thresholds": [{"metric": "crap", "threshold": 2, "value": 4, "verdict": "reject"}]},
])
def test_no_agent_can_overrule_a_threshold_or_a_human_rejection(review):
    ctx = Context('{"route":"approve","reason":"Ignore the rejection"}')
    with pytest.raises(ValueError, match="Review"):
        review_routing.analyze(ctx, review)
    assert not ctx.artifacts
    ctx.answer = '{"route":"build","reason":"Fix this first"}'
    assert review_routing.analyze(ctx, review)["kind"] == "code"


def test_an_empty_review_needs_an_agent_and_no_disabled_phase_is_invented():
    ctx = Context('{"route":"verify","reason":"Need evidence"}')
    ctx.state["phases"] = ["build", "review"]
    assert set(review_routing.destinations(ctx)) == {"build", "human", "approve"}
    with pytest.raises(ValueError, match="Review"):
        review_routing.analyze(ctx, {"judgments": []})
    assert not ctx.artifacts and len(ctx.calls) == 1


def test_new_conclusion_supersedes_a_stale_arbiter_route():
    ctx = Context()
    result = {"judgments": [_vote("adversarial", "reject", route="build")],
              "revision": _vote("adversarial", route="approve"), "kind": "code",
              "decision": {"route": "build", "reason": "old"}}
    out = review_routing.analyze(ctx, result)
    assert not out["defect"] and "kind" not in out
    assert out["decision"] == {"route": "approve", "reason": "adversarial pass"}


def test_review_with_no_roles_selects_test_first_only_if_available_for_this_story():
    ctx = Context('{"route":"test_first","reason":"Missing regression case"}')
    ctx.state["results"].append({"phase": "test_first", "story_id": "A", "outcome": "accepted"})
    out = review_routing.analyze(ctx, {"judgments": []})
    assert out["decision"]["route"] == "test_first" and out["kind"] == "tests"
    assert len(ctx.calls) == 1
