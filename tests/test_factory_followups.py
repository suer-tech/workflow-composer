"""End-to-end follow-ups with a temporary factory, a fake OCR adapter and scripted agents."""
import json
import subprocess
from contextlib import closing
from types import SimpleNamespace

import pytest
import test_factory
from test_factory import UID, setup_factory_repository
from test_factory_reliability import finished
from test_factory_route import proposal
from test_ocr_gate import PASS, REJECT, decide, diagnosis, launch, stages

from wf_composer import factory_followups, factory_ledger, factory_stats, projects

local = test_factory.local

VISION = {"key": "vision-retry", "title": "Investigate a lost retry",
              "description": "Check the separate failure after the fallback returns a service message."}
OTHER = {"key": "unrelated", "title": "Unconfirmed issue", "description": "Insufficient evidence."}
CREATE = {"id": "f1", "decision": "create", "reason": "Independent failing branch."}
SKIP = {"id": "f2", "decision": "skip", "reason": "No evidence for this hypothesis."}


def responses(*, route="normal", commit=None, suggestions=(VISION,), votes=(CREATE,), judge=PASS):
    proposed = dict(proposal(route, "no_defect"), follow_ups=list(suggestions))
    if commit:
        proposed["commit"] = commit
    review = dict(judge, route=route, route_decision="accept")
    if votes is not None:
        review["follow_ups"] = list(votes)
    return [diagnosis(), PASS, proposed, review]


def run(local, monkeypatch, answers, *, automation="manual", decider="agent", phases=("plan",)):
    app, _ = local
    # Keep the one-message window full, as it is after a real single delivery.
    export = app.factory.export

    def single(project):
        profile = export(project)
        profile["options"]["intake"] = "single"
        return profile

    monkeypatch.setattr(app.factory, "export", single)
    # Drive queued work with an explicit foreground tick, independent of scheduler timing.
    monkeypatch.setattr(app.factory, "dispatch", lambda *args: None)
    _, rid, calls, reads = launch(local, monkeypatch, answers, downstream=phases,
                                  automation=automation, route_decider=decider)
    return rid, finished(app, rid), calls, reads


def follow_up_events(app, rid):
    return [e["payload"] for e in app.engine.events(rid) if e["kind"] == "follow_up"]


@pytest.mark.parametrize(("mode", "reviews", "expected"), [
    ("off", [], "created"),
    ("human", [], "created"),
    ("agent", [], None),
    ("agent", [{"verdict": "pass", "follow_ups": [CREATE]}], "queued"),
    ("hybrid", [{"verdict": "pass", "follow_ups": [CREATE]}, {"verdict": "pass", "follow_ups": [SKIP]}], None),
])
def test_verify_follow_up_never_auto_starts_without_explicit_confirmation(local, monkeypatch, mode, reviews, expected):
    app, pid = local
    rid, end, _, _ = run(local, monkeypatch, responses(suggestions=(), votes=()), automation="auto")
    assert end["status"] == "done"
    with closing(app.store.connect()) as db:
        state, config = map(json.loads, db.execute(
            "SELECT state_json, config_json FROM runs WHERE run_id=?", (rid,)).fetchone())
    config["phases"]["verify"]["gate"]["mode"] = mode
    ctx = SimpleNamespace(phase="verify", engine=app.engine, state=state, config=config, task=state["task"], run_id=rid)
    proposed = factory_followups.proposals([VISION])
    factory_followups.from_verify(ctx, proposed, reviews)
    if expected is None:
        assert not follow_up_events(app, rid)
        return
    factory_followups.from_verify(ctx, proposed, reviews)
    events = follow_up_events(app, rid)
    assert [e["status"] for e in events] == [expected, "existing"]
    assert events[0]["task_id"] == events[1]["task_id"]
    parent, child = app.factory.board(pid)["tasks"]
    assert child["parent_task_id"] == parent["id"] and child["status"] == expected
    prompt = projects.get_task(app.store, child["id"])["prompt"]
    assert ("Заключение судьи" in prompt) == (expected == "queued")


def test_closed_case_only_creates_independently_approved_items(local, monkeypatch):
    app, pid = local
    answers = responses(suggestions=(VISION, OTHER), votes=(SKIP, CREATE))
    rid, state, calls, _ = run(local, monkeypatch, answers)
    assert state["status"] == "done", state.get("decision")
    assert state["routing"]["outcome"] == "close_case"
    assert stages(app, rid) == ["ocr_agent", "ocr_gate", "route", "route_gate"]
    assert all(value in calls[-1]["prompt"] for value in ("f1", "f2", VISION["title"], OTHER["title"]))
    board = app.factory.board(pid)
    assert board["runtime"]["accepted"] == 1 and not board["runtime"]["receiving"]
    parent, child = board["tasks"]
    assert parent["id"] == state["task_id"] == child["parent_task_id"]
    assert child["status"] == "created" and not child["run_id"]
    assert child["version"] == parent["version"] and child["policy"] == parent["policy"]
    for entries in (state["routing"]["follow_ups"], parent["follow_ups"]):
        items = {item["id"]: item for item in entries}
        assert items["f1"]["task_id"] == child["id"]
        assert items["f1"]["decision"] == "create" and items["f1"]["reason"] == CREATE["reason"]
        assert items["f2"]["decision"] == "skip" and not items["f2"].get("task_id")
    event, = follow_up_events(app, rid)
    assert event["task_id"] == child["id"] and event["source_task_id"] == parent["id"]
    assert event["status"] == "created" and event["title"] == VISION["title"]
    prompt = projects.get_task(app.store, child["id"])["prompt"]
    assert VISION["title"] in prompt and VISION["description"] in prompt
    assert "private-field" not in prompt and "private-document" not in prompt
    with closing(app.store.connect()) as db:
        assert factory_ledger.linked(db, pid, UID) == parent["id"]
    assert app.factory.notify(pid, "/trace " + UID + " new evidence", "second")["status"] == "supplement"
    latest = next(e for e in app.factory.state(pid)["events"] if e["status"] == "supplement")
    assert latest["task_id"] == parent["id"]
    assert len(app.factory.board(pid)["tasks"]) == 2


def test_already_fixed_can_queue_an_independent_case_without_recursive_children(local, monkeypatch):
    app, pid = local
    setup_factory_repository(app, pid)
    root = projects.get_project(app.store, pid)["path"]
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    parent_answers = responses(route="already_fixed", commit=commit)
    # The child model may still emit a fresh, accepted suggestion despite its instructions.
    child_answers = responses(suggestions=(OTHER,))
    rid, state, calls, reads = run(local, monkeypatch, parent_answers + child_answers,
                                  automation="auto", phases=("test_first",))
    assert state["status"] == "done", state.get("decision")
    assert state["routing"]["route"] == "already_fixed"
    assert state["routing"]["outcome"] == "close_case"
    parent, child = app.factory.board(pid)["tasks"]
    assert child["status"] == "queued" and child["parent_task_id"] == parent["id"]
    assert follow_up_events(app, rid)[0]["status"] == "queued"
    app.factory.tick()
    child_run = next(t["run_id"] for t in app.factory.board(pid)["tasks"] if t["id"] == child["id"])
    assert child_run and child_run != rid
    end = finished(app, child_run)
    assert end["status"] == "done", end.get("decision")
    assert stages(app, child_run) == ["ocr_agent", "ocr_gate", "route", "route_gate"]
    with closing(app.store.connect()) as db:
        row = db.execute("SELECT state_json FROM runs WHERE run_id=?", (child_run,)).fetchone()
        task = json.loads(row[0])["task"]
        assert task["ocr_run_id"] == UID and task["followup_key"].startswith("followup:")
        assert task["parent_task_id"] == parent["id"]
        assert factory_ledger.linked(db, pid, UID) == parent["id"]
    assert VISION["description"] in calls[4]["prompt"]
    assert len(reads) == 2 and len(calls) == 8
    assert not follow_up_events(app, child_run)
    assert len(app.factory.board(pid)["tasks"]) == 2
    assert factory_stats.overview(app.store, pid)["counts"]["cases"] == 2


@pytest.mark.parametrize("judge,votes", [
    pytest.param(PASS, None, id="missing-votes"),
    pytest.param(PASS, (dict(SKIP, id="f1"),), id="explicit-skip"),
    pytest.param(PASS, (dict(CREATE, id="f2"),), id="wrong-id"),
    pytest.param(PASS, (dict(CREATE, reason=" "),), id="blank-reason"),
    pytest.param(PASS, (CREATE, dict(SKIP, id="f1")), id="conflicting-votes"),
    pytest.param(REJECT, (CREATE,), id="route-rejected"),
])
def test_no_side_effect_without_both_approvals(local, monkeypatch, judge, votes):
    app, pid = local
    rid, state, _, _ = run(local, monkeypatch, responses(judge=judge, votes=votes), automation="auto")
    if judge == REJECT:
        assert state["decision"]["kind"] == "factory_route"
        state = decide(app, rid, state, "inconclusive")
    assert state["status"] == "done", state.get("decision")
    assert len(app.factory.board(pid)["tasks"]) == 1
    assert not follow_up_events(app, rid)


def test_wait_for_owner_and_reuse_existing_follow_up_on_rerun(local, monkeypatch):
    app, pid = local
    changed_title = dict(VISION, title="Check retry handling again")
    rid, state, _, _ = run(local, monkeypatch, responses() + responses(suggestions=(changed_title,)),
                           decider="human")
    assert state["decision"]["kind"] == "factory_route"
    assert len(app.factory.board(pid)["tasks"]) == 1
    assert not follow_up_events(app, rid)
    state = decide(app, rid, state, "close_case")
    assert state["status"] == "done"
    parent, child = app.factory.board(pid)["tasks"]
    second = app.engine.start(parent["id"], app.workflow(parent["id"]))
    rerun = finished(app, second)
    assert rerun["decision"]["kind"] == "factory_route"
    rerun = decide(app, second, rerun, "close_case")
    assert rerun["status"] == "done"
    assert rerun["routing"]["follow_ups"][0]["task_id"] == child["id"]
    assert follow_up_events(app, second)[0]["status"] == "existing"
    assert len(projects.list_tasks(app.store, pid)) == 2
    assert app.factory.board(pid)["runtime"]["accepted"] == 1
