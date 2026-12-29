"""Exercise real queue transitions with disposable worktrees and scripted model replies."""

import json
import sys
from contextlib import closing

import pytest
import test_pipeline_engine as support
from test_artifact_revision import calls

from wf_composer.engine_storage import load_run
from wf_composer.pipeline import Engine


@pytest.fixture(name="case")
def engine_case():
    c = support.EngineTests()
    c.setUp()
    try:
        yield c
    finally:
        c.doCleanups()


def start(
    c,
    decisions,
    *,
    code=1,
    mode="agent",
    large=False,
    review=False,
    reject_review=False,
):
    c.enable("build", "verify")
    if review:
        c.enable("review")
        review_cfg = c.cfg["phases"]["review"]
        review_cfg["settings"].update(roles=["correctness"], clean_runs_required=1)
        review_cfg["gate"].update(
            mode="agent" if reject_review else "off", reviewers=["judge"]
        )
    cfg = c.cfg["phases"]["verify"]
    cfg["settings"].update(checks=["lint"], post_code=False)
    cfg["gate"].update(mode=mode, reviewers=["judge"], max_retries=1)
    count = c.root / "count"
    cmd = {
        "purpose": "lint",
        "language": "python",
        "argv": [
            sys.executable,
            "-c",
            (f"open({str(count)!r},'a').write('x'); print('X' * {1000001 if large else 5}); "
             f"print('actual lint result'); raise SystemExit({code})"),
        ],
    }
    answers = iter(decisions)
    c.prompts = []

    def runner(**kwargs):
        prompt = kwargs["prompt"]
        c.prompts.append(prompt)
        if (
            "Verify · анализ результатов" in prompt
            or "Review · анализ заключений" in prompt
        ):
            assert not kwargs["writable"] and not kwargs.get("session_id")
            reply = next(answers)
            return {
                "text": json.dumps(reply) if isinstance(reply, dict) else reply,
                "status": "ok",
            }
        if reject_review and "Review the current story changes" in prompt:
            return {
                "text": json.dumps({"verdict": "reject", "feedback": "code issue"}),
                "status": "ok",
            }
        return c.run_model(**kwargs)

    c.engine.runner = runner
    return c.start(init_git=True, allow_empty_commit=True, commands=[cmd])


def state(c, rid):
    with closing(c.store.connect()) as db:
        return load_run(db, rid)[1]


def routes(c, rid, phase="verify"):
    return [
        e["payload"]["route"]
        for e in c.engine.events(rid)
        if e["kind"] == phase + "_route"
    ]


NEXT = {"route": "review", "reason": "Pre-existing unrelated lint"}
FIX = {"route": "build", "reason": "Repair this Story only"}


@pytest.mark.parametrize("decision", [NEXT, FIX])
def test_identical_failures_can_advance_or_return_as_directed_by_executor(
    case, decision
):
    c = case
    rid = start(c, [decision, NEXT], review=True, large=decision == NEXT)
    c.wait(rid, "done", timeout=60)
    seq = calls(c, rid)
    expected = ["build", "review"] if decision == FIX else ["review"]
    assert routes(c, rid) == expected
    assert seq.count("verify_analysis") == seq.count("gate") == len(expected)
    assert seq.index("verify_analysis") < seq.index("gate") < seq.index("review")
    assert seq.count("build") + seq.count("revision") == len(expected)
    assert all(len(p) < 50000 for p in c.prompts)
    assert "actual lint result" in c.prompts[-1] and NEXT["reason"] in c.prompts[-1]
    result = [r for r in state(c, rid)["results"] if r["phase"] == "verify"][-1][
        "result"
    ]
    assert result["checks"][0]["exit_code"] == 1
    assert not result["defect"] and result["decision"]["route"] == "review"
    if decision == NEXT:
        assert len(result["checks"][0]["output"]) > 1000000
        assert "verify-check-1-output.log" in c.prompts[-1]
    else:
        assert any(
            FIX["reason"] in p and "Implement this story" in p for p in c.prompts
        )


def test_judge_can_reject_a_return_without_repeating_measurements(case):
    c = case
    c.gates = [
        {"verdict": "reject", "feedback": "Check the baseline"},
        {"verdict": "pass"},
    ]
    rid = start(c, [FIX, NEXT])
    c.wait(rid, "done")
    assert calls(c, rid)[-4:] == ["verify_analysis", "gate"] * 2
    assert "Check the baseline" in c.prompts[-2] and FIX["reason"] in c.prompts[-2]
    assert routes(c, rid) == ["review"]
    assert (c.root / "count").read_text() == "x"
    assert calls(c, rid).count("build") == 1


def test_success_does_not_override_an_agent_request_for_fresh_checks(case):
    c = case
    rid = start(
        c,
        [{"route": "verify", "reason": "repeat to check stability"}, NEXT],
        code=0,
        mode="off",
    )
    c.wait(rid, "done")
    assert routes(c, rid) == ["verify", "review"]
    assert (c.root / "count").read_text() == "xx"
    assert "gate" not in calls(c, rid)


@pytest.mark.parametrize(
    "invalid", ["Build", {"route": "test_first", "reason": "off"}, {"route": "build"}]
)
def test_invalid_or_disabled_route_does_not_guess_even_after_restart(case, invalid):
    c = case
    rid = start(c, [invalid, NEXT])
    first = c.wait(rid, "waiting", "operation_failed")
    assert not routes(c, rid) and "gate" not in calls(c, rid)
    assert "маршрут" in first["decision"]["prompt"]
    c.engine = Engine(c.store, runner=c.engine.runner)
    c.decide(rid, first, "retry")
    c.wait(rid, "done")
    assert routes(c, rid) == ["review"]
    assert (c.root / "count").read_text() == "x"


def test_rejected_review_is_examined_before_rework(case):
    c = case
    rid = start(c, [NEXT, FIX], mode="off", review=True, reject_review=True)
    s = c.wait(rid, "waiting", "operation_failed", timeout=60)
    assert s["decision"]["details"]["phase"] == "verify"
    assert calls(c, rid)[:8] == [
        "build",
        "classification",
        "verify_analysis",
        "review",
        "review_analysis",
        "gate",
        "revision",
        "classification",
    ]
    assert routes(c, rid, "review") == ["build"]


def test_human_answer_goes_back_to_executor_with_original_checks(case):
    c = case
    rid = start(
        c, [{"route": "human", "reason": "What should be checked?"}, NEXT], mode="off"
    )
    pause = c.wait(rid, "waiting", "quality_intervention")
    c.decide(rid, pause, "answer", {"answer": "Compare the affected module only"})
    c.wait(rid, "done")
    assert "Compare the affected module only" in c.prompts[-1]
    assert (c.root / "count").read_text() == "x"
    assert routes(c, rid) == ["human", "review"]


def test_legacy_reanalysis_requires_unchanged_files_and_retains_queue(monkeypatch):
    from types import SimpleNamespace

    from wf_composer.test_recovery import offer
    from wf_composer.verify_routing import check_options, restore

    scope = {"project": "module", "tree": "tree", "files": ["test_one.py"]}
    failed = {
        "phase": "verify",
        "story_id": "A",
        "snapshot": {"tree": "tree"},
        "attempt_id": "previous",
        "outcome": "rejected",
        "result": {
            "defect": True,
            "checks": [
                {"purpose": "test", "scope": scope, "exit_code": 1},
                {"purpose": "coverage", "sha256": "digest"},
            ],
        },
    }
    work = {
        "phase": "build",
        "story_id": "A",
        "return_from": "verify",
        "revision_paths": {"changes.json": "old"},
    }
    queued = {"phase": "verify", "story_id": "A", "recheck": True}
    state = {
        "decision": {"kind": "operation_failed", "actions": ["retry", "stop"]},
        "answer_key": "recovery",
        "results": [failed],
        "snapshot": failed["snapshot"],
        "counts": {"A": 0},
        "queue": [
            work,
            queued,
            {"phase": "review", "story_id": "A"},
            {"phase": "build", "story_id": "B"},
        ],
    }
    paths = {}
    ctx = SimpleNamespace(
        state=state,
        item=work,
        sid="A",
        paths=lambda: paths,
        config={"phases": {"build": {"settings": {"max_corrections": 2}}}},
        engine=SimpleNamespace(store=None),
        workspace=None,
        run_id="run",
        task={"id": "task"},
    )
    assert offer(state, None)["actions"] == ["retry", "stop"]
    monkeypatch.setattr(
        "wf_composer.git_ops.check_run_workspace", lambda *a, **k: {"tree": "changed"}
    )
    with pytest.raises(ValueError, match="изменились"):
        restore(ctx)
    assert state["queue"][0] is work
    monkeypatch.setattr(
        "wf_composer.git_ops.check_run_workspace", lambda *a, **k: {"tree": "tree"}
    )
    restore(ctx)
    assert paths == work["revision_paths"]
    assert state["queue"][0]["revision_of"] == "previous"
    assert not queued["recheck"] and state["counts"]["A"] == 1
    assert [s["phase"] for s in state["queue"]] == ["verify", "review", "build"]
    assert check_options(ctx) == {
        "verify_scope": scope,
        "local_checks": {"coverage": "digest"},
    }
    state["snapshot"] = {"tree": "other"}
    assert check_options(ctx) == {}
