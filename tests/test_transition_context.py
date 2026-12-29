"""The inspector must show what the runner receives, without re-executing a phase."""
from contextlib import closing
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import test_pipeline_engine as support
from wf_composer.config import PHASES, REVIEW_ROLES, factory_preset
from wf_composer.model_context import recorded_request
from wf_composer.settings import SettingsService
from wf_composer.transition_preview import preview


@pytest.fixture
def case():
    c = support.EngineTests()
    c.setUp()
    try:
        c.app = SimpleNamespace(store=c.store, settings=SettingsService(c.store), engine=c.engine)
        yield c
    finally:
        c.doCleanups()


def text(request):
    return "".join(p["before"] + p["text"] for p in request["parts"])


def test_installed_instructions_are_frozen_and_remain_overridable(case):
    c = case
    pid, service = c.project["id"], c.app.settings
    defaults = service.prompt_snapshot(pid, include_defaults=True)
    assert set(defaults) == set(PHASES)
    for records in defaults.values():
        for role in ["executor", "reviewer", *("reviewer:" + r for r in (*REVIEW_ROLES, "judge", "adversarial"))]:
            assert records[role]["version"] == 0 and records[role]["text"].strip()
    assert "синтетические данные" in defaults["test_first"]["executor"]["text"]
    assert "точный ID теста" in defaults["verify"]["executor"]["text"]
    assert "конкретное утверждение" in defaults["review"]["reviewer:test_completeness"]["text"]
    assert "контрпример" in defaults["review"]["reviewer:adversarial"]["text"]
    assert not service.prompt_history(pid, "plan", "executor")
    c.enable("enrich", "plan")
    c.cfg["phases"]["enrich"]["settings"]["briefing"] = False
    body = dict(config=c.cfg, source="enrich", target="plan")
    planned = text(preview(c.app, c.task, body))
    assert planned.count(defaults["plan"]["executor"]["text"]) == 1
    rid = c.start()
    c.wait(rid, "done")
    assert service.save_prompt(pid, "plan", "executor", "Custom")["version"] == 1
    assert text(recorded_request(c.store, rid, "enrich")["request"]) == c.calls[0]["prompt"] == planned
    assert text(preview(c.app, c.task, body)).startswith("Custom\n\nTask:")
    c.cfg["phases"]["plan"]["input_exclusions"] = {"executor":["instruction"]}
    assert "Custom" not in text(preview(c.app, c.task, body))


def test_review_role_precedence_for_drafts_and_saved_versions(case):
    c = case
    c.enable("review")
    c.cfg["phases"]["review"]["settings"]["roles"] = ["security"]
    body = dict(config=c.cfg, source="review", scenario="incoming", target="review", reviewer="security")
    assert "границы доверия" in text(preview(c.app, c.task, body))
    draft = dict(phase="review", role="reviewer", text="Common")
    assert text(preview(c.app, c.task, dict(body, pending=[draft]))).startswith("Common\n")
    c.app.settings.save_prompt(c.project["id"], **draft)
    assert text(preview(c.app, c.task, body)).startswith("Common\n")
    c.app.settings.save_prompt(c.project["id"], "review", "reviewer:security", "Individual")
    assert text(preview(c.app, c.task, dict(body, pending=[draft]))).startswith("Individual\n")


def test_preview_matches_actual_plan_and_does_not_run_tools(case):
    c = case
    c.enable("enrich", "plan")
    c.cfg["phases"]["enrich"]["settings"]["briefing"] = False
    root = Path(c.project["path"])
    glossary = root / ".wf-composer" / "glossary.md"
    glossary.write_text("Terms <b>literal</b> and кириллица", encoding="utf-8")
    c.app.settings.save_prompt(c.project["id"], "plan", "executor", "Original instruction.")
    body = dict(config=c.cfg,source="enrich",target="plan")
    planned = preview(c.app, c.task, body)
    assert "Terms" in text(planned) and "Original instruction." in text(planned)
    assert len(c.calls) == 0
    with closing(c.store.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
    rid = c.start()
    c.wait(rid,"done")
    glossary.write_text("Replaced",encoding="utf-8")
    c.app.settings.save_prompt(c.project["id"], "plan", "executor", "Future instruction.")
    actual = recorded_request(c.store,rid,"enrich")
    assert actual["selected"]["phase"] == "plan"
    assert text(actual["request"]) == c.calls[0]["prompt"] == text(planned)
    assert recorded_request(c.store, rid, "verify")["selected"] is None
    assert text(preview(c.app, c.task, body)) != text(planned)
    assert not any("request" in e["payload"] for e in c.engine.events(rid))
    assert "Terms" not in json.dumps(c.engine.events(rid))
    other = c.start()
    c.wait(other, "done")
    with pytest.raises(ValueError):
        recorded_request(c.store, other, "enrich", actual["selected"]["call_id"])


def test_verify_review_preview_has_ordered_evidence_and_selected_story(case):
    c = case
    c.enable("enrich","plan","build","verify","review")
    c.cfg["phases"]["review"]["settings"]["roles"] = ["correctness","security"]
    c.cfg["phases"]["review"]["gate"]["reviewer_models"] = {"security":"custom-model"}
    tree = [{"id":"E","title":"Epic","stories":[{"id":s,"title":"Test " + s} for s in ("S1","S2")]}]
    c.engine.hierarchy.accept(c.task["id"], tree, revision=0)
    body = dict(config=c.cfg,source="verify",target="review",story_id="S2",reviewer="security",
                pending=[{"phase":"review","role":"reviewer:security","text":"Draft reviewer"}])
    request = preview(c.app,c.task,body)
    assert request["model"] == "custom-model"
    assert text(request).startswith("Draft reviewer\n\nTask: ")
    assert "Test S2" in text(request) and "Test S1" not in text(request)
    assert "Verification evidence:\n⟨Результаты Verify · test, lint⟩" in text(request)
    assert not request["resumed"]
    assert "implementation.md" in request["excluded"]
    c.cfg["phases"]["verify"]["settings"]["post_code"] = False
    through_checks = preview(c.app, c.task, dict(body, source="build"))
    assert "Verification evidence:\n⟨Результаты Verify" in text(through_checks)
    returned = preview(c.app,c.task,dict(body,target="build",scenario="defect",reviewer=None))
    assert not returned["resumed"]  # New Build attempt, same Story.
    assert "Замечания Verify" in text(returned)
    assert "Verification evidence:" not in text(returned)
    assert "verify.json" in returned["excluded"]
    assert c.app.settings.prompt_snapshot(c.project["id"]) == {}


def test_build_judge_preview_explains_conditional_routes_and_history(case):
    case.enable("enrich", "architect", "build")
    case.cfg["phases"]["build"]["gate"].update(mode="agent", reviewers=["judge"])
    planned = preview(case.app, case.task, dict(config=case.cfg, source="build", target="build",
                                                scenario="gate", gate=True, reviewer="judge"))
    assert "build, enrich, architect" in text(planned)
    assert text(planned).count("менее 10%") == 1
    assert any("reviewed_attempts" in note for note in planned["notes"])
    assert any("принятый контекст" in note for note in planned["notes"])


def test_gate_receives_actual_enrichment_in_preview_and_snapshot(case):
    c = case
    c.enable("enrich")
    phase = c.cfg["phases"]["enrich"]
    phase["settings"].update(briefing=False, code_research=False)
    phase["gate"].update(mode="agent", reviewers=["judge"])
    c.gates = [{"verdict": "pass"}]
    planned = preview(c.app, c.task, dict(config=c.cfg, source="enrich", target="enrich",
                                         scenario="gate", gate=True, reviewer="judge"))
    result = planned["parts"][-1]
    assert result["artifact"] == "context_pack.md"
    assert c.task["prompt"] in json.loads(result["text"])["text"]
    rid = c.start()
    c.wait(rid, "done")
    assert text(planned) == c.calls[0]["prompt"] == text(recorded_request(c.store, rid, "enrich")["request"])


@pytest.mark.parametrize("continue_gate", [False,True])
def test_journal_links_calls_by_real_session_and_keeps_retries_ordered(case, continue_gate):
    c = case
    c.enable("plan")
    phase = c.cfg["phases"]["plan"]
    phase["gate"].update(mode="agent", reviewers=["security"], max_retries=1)
    if continue_gate:
        phase["model_options"] = {"gate:security":{"session":"continue"}}
    c.gates = [{"verdict":"reject","feedback":"Check again"},{"verdict":"pass"}]
    rid = c.start()
    c.wait(rid,"done")
    events = c.engine.events(rid)
    starts = [event for event in events if event["kind"]=="call_started"]
    calls = [e["call"] for e in starts]
    assert [call["stage"] for call in calls] == ["plan","gate","revision","gate"]
    assert [call["resumed"] for call in calls] == [False,False,False,continue_gate]
    assert (calls[1]["session"]==calls[3]["session"]) == continue_gate
    assert len({call["session"] for call in calls}) == (3 if continue_gate else 4)
    for event in starts:
        assert "request" not in event["payload"]
        assert "session_id" not in event["call"]
    detail = recorded_request(c.store,rid,"plan",starts[1]["payload"]["call_id"])["request"]
    count = 2 if continue_gate else 1
    assert detail["session_usage"] == dict(calls=count,input_tokens=8*count,output_tokens=3*count,
                                          cached_input_tokens=2*count,partial=False,session_known=True)
    assert "session_id" not in detail
    assert detail["stage"] == "gate" and detail["recipient"] == "gate:security"
    assert json.loads(detail["response"])["feedback"] == "Check again"


def test_archived_calls_include_gate_retries_and_are_bound_to_selection(case):
    c = case
    c.enable("plan")
    c.cfg["phases"]["plan"]["gate"].update(mode="agent", max_retries=1)
    c.gates = [{"verdict":"reject", "feedback":"Recheck entry point"}, {"verdict":"pass"}]
    rid = c.start()
    c.wait(rid, "done")
    log = recorded_request(c.store,rid,"plan")
    assert len(log["calls"]) == len(c.calls) == 4
    for call, actual in zip(log["calls"], c.calls):
        saved = recorded_request(c.store,rid,"plan",call["call_id"])
        assert text(saved["request"]) == actual["prompt"]
    assert "Recheck entry point" in text(log["request"])
    assert log["selected"]["input_tokens"] == 8
    with c.store.transaction() as db:
        db.execute("UPDATE events SET payload=json_remove(payload,'$.request') WHERE run_id=?", (rid,))
    assert recorded_request(c.store,rid,"plan")["request"] is None


def test_project_review_incoming_does_not_invent_story(case):
    c = case
    c.cfg = factory_preset("review")
    request = preview(c.app,c.task,dict(config=c.cfg,source="review",target="review",
                                      scenario="incoming",reviewer="correctness"))
    run = c.start()
    c.wait(run,"done")
    assert text(request) == c.calls[0]["prompt"]
    assert "Current story:" not in text(request)
    assert "Review the existing project" in text(request)

def test_assembly_deduplicates_and_applies_exclusions_in_real_call(case):
    c = case
    c.enable("enrich", "plan")
    c.cfg["phases"]["enrich"]["settings"].update(briefing=False, code_research=False, use_glossary=False, use_kb=False)
    body = dict(config=c.cfg, source="plan", target="plan", scenario="incoming")
    first = preview(c.app,c.task,body)
    task = c.task["prompt"]
    assert text(first).count(task) == 1
    assert sum("duplicate" in r for r in first["assembly"]["rows"]) == 2
    c.cfg["phases"]["plan"]["input_exclusions"] = {"executor":["task"]}
    planned = preview(c.app,c.task,body)
    assert "Task: " not in text(planned)
    assert text(planned).count(task) == 1
    assert "context_pack.md" in [p["artifact"] for p in planned["parts"]]
    rid = c.start()
    c.wait(rid,"done")
    actual = recorded_request(c.store,rid,"plan",incoming=True)
    assert text(planned) == c.calls[0]["prompt"] == text(actual["request"])
    assert recorded_request(c.store,rid,"enrich",incoming=True)["calls"] == []


def test_assembly_keeps_reviewer_gate_and_executor_separate(case):
    c = case
    c.enable("enrich","plan","build","verify","review")
    phase = c.cfg["phases"]["review"]
    phase["settings"]["roles"] = ["correctness","security"]
    phase["gate"].update(mode="agent", reviewers=["security"])
    phase["input_exclusions"] = {"reviewer:security":["story","task","verify.json"],
                                 "gate:security":["plan.md"]}
    base = dict(config=c.cfg,source="review",target="review",scenario="incoming",reviewer="security")
    security = preview(c.app,c.task,base)
    assert "Task: " not in text(security) and "Current story:" not in text(security)
    assert "Verification evidence:" not in text(security)
    assert "Return only JSON" in text(security)
    other = preview(c.app,c.task,dict(base,reviewer="correctness"))
    assert "Task: " in text(other) and "Verification evidence:" in text(other)
    assert text(other).count("Current story:") == 1 and "Story:\n" not in text(other)
    gate = preview(c.app,c.task,dict(base,gate=True,scenario="gate"))
    assert gate["assembly"]["recipient"] == "gate:security"
    assert "Task: " in text(gate) and "plan.md" in gate["excluded"]
    assert gate["parts"][-1]["label"] == "Результат фазы"
    phase["input_exclusions"] = {"reviewer:security":["required"]}
    with pytest.raises(ValueError):
        preview(c.app,c.task,base)

def test_test_first_second_request_uses_paths_and_shared_executor_settings(case):
    c = case
    c.enable("enrich","test_first","build")
    phase = c.cfg["phases"]["test_first"]
    phase["settings"]["cfg"] = True
    body = dict(source="test_first",target="test_first",scenario="incoming",config=c.cfg)
    design = preview(c.app,c.task,body)
    assert "Mermaid" in text(design)
    assert "Test paths:" not in text(design)
    writing = preview(c.app,c.task,dict(body,step="tests"))
    assert "Test paths:" in text(writing) and writing["resumed"]
    phase["input_exclusions"] = {"executor":["test_paths.md"]}
    assert "Test paths:" not in text(preview(c.app,c.task,dict(body,step="tests")))


@pytest.mark.parametrize("phase", ["architect", "plan", "test_first", "build", "verify", "review", "approve"])
@pytest.mark.parametrize("reviewer", [None, "judge"])
def test_route_handoff_reaches_each_recipient_once(phase, reviewer):
    from wf_composer.model_context import compose
    config = {"phases": {phase: {"model": None, "gate": {"model": None}}}}
    task = {"prompt": "Source incident"}
    outcome = "Different wording should not affect the route. Use the reviewed case."
    files = {"route.md": outcome}
    args = (config, {}, phase, task, None, files, "Read the artifacts")
    prompt, _ = compose(*args, reviewer=reviewer)
    assert prompt.count(outcome) == 1
    assert next(p for p in prompt.parts if p["text"] == outcome)["artifact"] == "route.md"
    config["phases"][phase]["input_exclusions"] = {prompt.assembly["recipient"]: ["route.md"]}
    assert outcome not in compose(*args, reviewer=reviewer)[0]
    config["phases"][phase]["input_exclusions"] = {}
    files.clear()
    assert "route.md" not in [p["artifact"] for p in compose(*args, reviewer=reviewer)[0].parts]
