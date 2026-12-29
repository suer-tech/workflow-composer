import json
import sys
from contextlib import closing

import pytest

from wf_composer import projects
from wf_composer.config import factory_preset
from wf_composer.phase_quality import _execute_check
from wf_composer.pipeline import Engine
from wf_composer.store import Store


@pytest.fixture
def run(tmp_path):
    store = Store(tmp_path / "store.db")
    project = projects.open_project(store, tmp_path / "repo")
    task = projects.create_task(store, project["id"], "Implement the task")
    calls = []

    def runner(**request):
        calls.append(request)
        return dict(status="ok", text=json.dumps({"argv": [sys.executable, "-c", "pass"]}),
                    session_id="session", input_tokens=8, output_tokens=1)

    engine = Engine(store, runner=runner)
    engine._launch = lambda rid: None
    cfg = factory_preset("fast")
    for name, phase in cfg["phases"].items():
        phase["enabled"] = name == "plan"
    return engine, engine.start(task["id"], cfg), calls


def decide(engine, rid, action):
    decision = engine.state(rid)["decision"]
    engine.decide(rid, decision["decision_id"], decision["revision"], action)


def test_declined_registration_can_be_reconsidered(run):
    engine, rid, calls = run
    def step(ctx):
        if ctx.phase == "complete":
            return []
        _execute_check(ctx, "test", "custom")
        return []
    engine._step = step
    engine._drive(rid)
    decide(engine, rid, "reject")
    engine._drive(rid)
    decide(engine, rid, "retry")
    engine._drive(rid)
    assert engine.state(rid)["decision"]["kind"] == "register_test"
    decide(engine, rid, "register")
    engine._drive(rid)
    assert engine.state(rid)["status"] == "done"
    assert len(calls) == 2


def test_context_read_failure_preserves_successful_writes(run):
    engine, rid, calls = run
    def step(ctx):
        if ctx.phase == "complete":
            return []
        ctx.call("write once", writable=True)
        ctx.paths()["evidence.md"] = "../outside"
        ctx.read("evidence.md")
        return []
    engine._step = step
    engine._drive(rid)
    decide(engine, rid, "retry")
    def repaired(ctx):
        if ctx.phase == "complete":
            return []
        ctx.call("write once", writable=True)
        return []
    engine._step = repaired
    engine._drive(rid)
    assert len(calls) == 1
    assert engine.state(rid)["status"] == "done"


def test_interrupted_write_requires_reconciliation(run):
    engine, rid, calls = run
    def power_loss(**request):
        calls.append(request)
        raise SystemExit()
    engine.runner = power_loss
    engine._step = lambda ctx: ctx.call("write", writable=True)
    with pytest.raises(SystemExit):
        engine._drive(rid)
    restarted = Engine(engine.store)
    assert restarted.state(rid)["decision"]["actions"] == ["stop"]
    decide(restarted, rid, "stop")
    assert restarted.state(rid)["status"] == "failed"
    with closing(engine.store.connect()) as db:
        assert db.execute("SELECT status FROM calls").fetchone()[0] == "interrupted"
    assert len(calls) == 1


def test_finished_call_is_reused_after_restart(run):
    engine, rid, calls = run
    def step(ctx):
        if ctx.phase == "complete":
            return []
        ctx.call("write", writable=True)
        raise SystemExit()
    engine._step = step
    with pytest.raises(SystemExit):
        engine._drive(rid)
    restarted = Engine(engine.store, runner=engine.runner)
    restarted._launch = lambda rid: None
    decide(restarted, rid, "retry")
    def resume(ctx):
        if ctx.phase == "complete":
            return []
        assert ctx.call("write", writable=True)
        return []
    restarted._step = resume
    restarted._drive(rid)
    assert len(calls) == 1
    assert restarted.state(rid)["status"] == "done"


@pytest.mark.parametrize("action", ["accept", "skip"])
def test_hierarchy_and_decision_share_a_transaction(run, action):
    import sqlite3
    engine, rid, _ = run
    task_id = engine.state(rid)["task_id"]
    proposal = [{"id": "E", "title": "Epic", "stories": [{"id": "S", "title": "Story"}]}]
    draft = engine.hierarchy.save_draft(task_id, proposal)
    def step(ctx):
        if ctx.phase == "complete":
            return []
        ctx.item.update(proposal=proposal, hierarchy_revision=draft["revision"])
        ctx.ask("hierarchy", "Review proposal", ["accept", "skip"])
        return []
    engine._step = step
    engine._drive(rid)
    with engine.store.transaction() as db:
        db.execute("""CREATE TRIGGER broken_transition BEFORE INSERT ON events
            WHEN NEW.kind = 'decision' BEGIN SELECT RAISE(ABORT,'disk fault'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="disk fault"):
        decide(engine, rid, action)
    assert engine.hierarchy.get(task_id) == draft
    assert engine.state(rid)["status"] == "waiting"
    with engine.store.transaction() as db:
        db.execute("DROP TRIGGER broken_transition")
    decision = engine.state(rid)["decision"]
    decide(engine, rid, action)
    engine.decide(rid, decision["decision_id"], decision["revision"], action)
    result = engine.hierarchy.get(task_id)
    assert result["revision"] == draft["revision"] + 1
    assert result["accepted"] == (draft["draft"] if action == "accept" else [])
    assert result["draft"] is None

def test_fault_while_recording_completed_write_keeps_uncertain_marker(run):
    engine, rid, calls = run
    with engine.store.transaction() as db:
        db.execute("""CREATE TRIGGER broken_call_record BEFORE INSERT ON events
            WHEN NEW.kind = 'call_completed' BEGIN SELECT RAISE(ABORT,'disk fault'); END""")
    engine._step = lambda ctx: ctx.call("write", writable=True)
    engine._drive(rid)
    assert len(calls) == 1
    assert engine.state(rid)["decision"]["actions"] == ["stop"]
    with closing(engine.store.connect()) as db:
        assert db.execute("SELECT status FROM calls").fetchone()[0] == "interrupted"


def test_operator_evidence_is_only_shown_to_build_gate_on_matching_tree(run):
    from types import SimpleNamespace
    engine, _, _ = run
    config = factory_preset("fast")
    config["phases"]["build"]["gate"].update(mode="agent", reviewers=["judge"])
    ctx = SimpleNamespace(phase="build", config=config, read=lambda _: "summary", engine=engine, data={},
                          sid="S01", checkpoint=lambda *_: None,
                          state={"snapshot":{"tree":"original"}},
                          item={"id":"build-1","review_evidence":{"tree":"original","observations":"report"}})
    seen = []
    def review(ctx, result, reviewer, **options):
        seen.append(result)
        return {"verdict":"reject", "feedback":"needs work"}
    engine._review_output = review
    assert engine._gate(ctx,{}) == "needs work"
    assert seen[-1]["operator_observations_before_verify"]["observations"] == "report"
    ctx.state["snapshot"]["tree"] = "changed"
    assert engine._gate(ctx,{}) == "needs work"
    assert "operator_observations_before_verify" not in seen[-1]
