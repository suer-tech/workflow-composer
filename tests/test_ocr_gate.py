"""Use the real Intake and persisted Enrich worker with offline OCR and model fixtures."""
from contextlib import closing
import json
from pathlib import Path
from uuid import uuid4

import pytest

from test_factory import UID, alerts, local
from test_factory_reliability import finished
from wf_composer import ocr_source
from wf_composer.pipeline import Engine


def diagnosis(verdict="no_defect"):
    return dict(pipeline_run_id=UID, verdict=verdict, summary="Diagnosis "+verdict,
                evidence=["only a receipt date", "one retry"])


PASS = dict(verdict="pass", feedback="consistent with profile", findings=False)
REJECT = dict(verdict="reject", feedback="check the filing rule", findings=True)


def launch(local, monkeypatch, responses, *, mode="agent", automation="manual", retries=2,
           research=False, missing=False, reviewers=None, downstream=(), route_decider=None, reader=None,
           cause_analysis=None):
    app, pid = local
    alerts(app, pid, mode="launch")
    profile = app.factory.export(pid)
    profile["options"]["automation"] = automation
    enrich = profile["config"]["phases"]["enrich"]
    enrich["settings"]["code_research"] = research
    if cause_analysis:
        enrich["settings"]["cause_analysis"] = cause_analysis
    if route_decider:
        enrich["settings"]["route_decider"] = route_decider
    enrich["gate"].update(mode=mode, max_retries=retries, reviewers=reviewers or ["judge"],
                          reviewer_models={"judge":"pi/test/judge"})
    for key in downstream:
        phase = profile["config"]["phases"][key]
        phase["enabled"] = True
        phase["gate"]["mode"] = "off"
        if key == "plan":
            phase["settings"].update(auto_slice=False, decomposition_mode="existing")
    app.factory.save(pid, profile, importing=True)
    app.factory.control(pid, dict(action="start"))
    reads, calls = [], []
    def read(*args):
        reads.append(args)
        if reader:
            return reader(*args)
        return [dict(id=UID, profile="rtk2", text="private-document",
                     fields={"a":dict(value="private-field", empty_field_retries=1,
                           presence_check={"status":"present","probability":0.65,"threshold":0.6})},
                     events=[{"step":"fields","revision":"abcdef01","omitted":missing}])]
    monkeypatch.setattr(ocr_source, "_read", read)
    replies = iter(responses)
    def run(**kwargs):
        calls.append(kwargs)
        answer = next(replies)
        return dict(text=answer if isinstance(answer, str) else json.dumps(answer),
                    status="ok", session_id=str(uuid4()))
    app.engine.runner = run
    app.factory.notify(pid, "/trace "+UID)
    rid = app.factory.board(pid)["tasks"][0]["run_id"]
    return app, rid, calls, reads


def decide(app, rid, state, action):
    d = state["decision"]
    app.engine.decide(rid,d["decision_id"],d["revision"],action)
    return finished(app,rid)


def stages(app,rid):
    return [e["call"]["stage"] for e in app.engine.events(rid) if e["kind"]=="call_started"]


@pytest.mark.parametrize("verdict", ["confirmed","uncertain","no_defect"])
def test_judge_runs_before_any_ocr_decision(local,monkeypatch,verdict):
    app,rid,calls,reads = launch(local,monkeypatch,[diagnosis(verdict),PASS])
    state = finished(app,rid)
    assert stages(app,rid) == ["ocr_agent","ocr_gate"]
    judge = calls[1]
    assert judge["model"]=="pi/test/judge" and not judge["writable"]
    assert "private-document" not in judge["prompt"] and "private-field" not in judge["prompt"]
    assert all(fact in judge["prompt"] for fact in ("0.65", "threshold", "retries", "abcdef01"))
    assert "only a receipt date" in judge["prompt"] and "Diagnosis "+verdict in judge["prompt"]
    if verdict!="confirmed":
        d = state["decision"]
        assert d["kind"]=="ocr_decision"
        assert d["details"]["ocr_reviews"][0]["feedback"]==PASS["feedback"]
        assert d["details"]["diagnosis"]==verdict
        app.engine=Engine(app.store,runner=app.engine.runner)
        state=decide(app,rid,state,"close_case")
        assert state["delivery"]["status"]=="no_defect"
        report=next(a for a in state["artifacts"] if a["name"]=="summary_report.md")
        assert PASS["feedback"] in (Path(state["workspace"])/report["path"]).read_text("utf8")
    assert state["status"]=="done"
    assert len(calls)==2 and len(reads)==1
    with closing(app.store.connect()) as db:
        assert "private-document" not in db.execute("SELECT state_json FROM runs WHERE run_id=?",(rid,)).fetchone()[0]


def test_grouped_diagnosis_reaches_judge_and_artifact(local,monkeypatch):
    draft = diagnosis()
    draft["evidence"] = dict(pipeline_run_id=draft.pop("pipeline_run_id"),
                             requirements="configured fallback", actual="service reply",
                             code="lookup skipped", review=["other check"], verification={"call":3},
                             limits="no external replay", api_key="private-secret")
    app,rid,calls,_ = launch(local,monkeypatch,[draft,PASS])
    state = finished(app,rid)
    assert stages(app,rid)==["ocr_agent","ocr_gate"]
    assert state["decision"]["kind"]=="ocr_decision"
    report=next(a for a in state["artifacts"] if a["name"]=="diagnosis.md")
    for text in (calls[1]["prompt"], (Path(state["workspace"])/report["path"]).read_text("utf8")):
        for fact in ("configured fallback","service reply","lookup skipped","other check","verification","no external replay",UID):
            assert fact in text
        assert "private-secret" not in text


def test_unstructured_diagnosis_is_reviewed_without_inferring_a_decision(local,monkeypatch):
    analysis = "Unexpected result.\n\n| item | check |\n|---|---|\n| A | B |"
    app,rid,calls,_ = launch(local,monkeypatch,[analysis,PASS],automation="auto")
    state = finished(app,rid)
    assert stages(app,rid)==["ocr_agent","ocr_gate"]
    assert "Unexpected result." in calls[1]["prompt"] and "| A | B |" in calls[1]["prompt"]
    assert state["decision"]["details"]["diagnosis"]=="uncertain"
    assert analysis in state["decision"]["details"]["text"]


def test_free_form_handoff_from_diagnosis_through_routing(local,monkeypatch):
    analysis = "## Verification\n\n| item | check |\n|---|---|\n| A | B |"
    note = "Events confirm correct handling."
    decision = "Valid route under reviewed requirements."
    replies = [
        json.dumps(dict(verdict="no_defect",pipeline_run_id=UID))+"\n"+analysis,
        '{"verdict":"pass","findings":false}\n'+note,
        '{"route":"normal","diagnosis":"no_defect"}\n'+decision,
        '{"route":"normal","route_decision":"accept","verdict":"pass","findings":false}\nChecked the evidence.',
    ]
    app,rid,calls,_ = launch(local,monkeypatch,replies,downstream=("plan",),route_decider="agent")
    state = finished(app,rid)
    assert state["status"]=="done", state.get("decision")
    assert stages(app,rid)==["ocr_agent","ocr_gate","route","route_gate"]
    assert "| A | B |" in calls[1]["prompt"]
    assert analysis in calls[2]["prompt"] and note in calls[2]["prompt"]
    assert decision in calls[3]["prompt"]
    assert [e["payload"]["verdict"] for e in app.engine.events(rid)
            if e["kind"]=="call_completed" and "verdict" in e["payload"]] == ["pass", "pass"]
    report = next(a for a in state["artifacts"] if a["name"]=="route.md")
    assert "Checked the evidence." in (Path(state["workspace"])/report["path"]).read_text("utf8")


def test_handoff_does_not_consume_fences_inside_the_document():
    from wf_composer.text_formats import handoff
    head = '```json\n{"verdict":"pass"}\n```'
    body = '# Notes\n\n```json\n{"verdict":"reject"}\n```'
    assert handoff(head+"\n"+body,"feedback")==dict(verdict="pass",feedback=body)
    assert handoff("Reason\n"+head,"feedback") is None


def test_evidence_keeps_mixed_facts_and_checks_nested_source():
    assert ocr_source.evidence_lines("one fact")==["one fact"]
    assert ocr_source.evidence_lines(dict(key_findings="first",prompt_mismatch="second",api_key="omit"))==[
        "key_findings — first","prompt_mismatch — second"]
    assert ocr_source.evidence_sources(dict(evidence=[{"pipeline_run_id":"other"},
        {"pipeline_run_id":"comparison", "ref":1}]))==["other"]
    assert ocr_source.evidence_lines(["one fact", {"call":3}, "one fact", " "]) == ["one fact",'{"call": 3}']
    assert ocr_source.evidence_sources(dict(pipeline_run_id=UID, evidence={"pipeline_run_id":"other"}))==[UID,"other"]


@pytest.mark.parametrize("mode,automatic,missing,verdict",[
    ("agent",True,False,PASS),("hybrid",False,False,PASS),
    ("agent",True,True,PASS),("agent",False,False,dict(PASS,findings=True))])
def test_auto_close_uses_reviewed_diagnosis_without_counting_missing_pages(local,monkeypatch,mode,automatic,missing,verdict):
    app,rid,calls,_ = launch(local,monkeypatch,[diagnosis(),verdict],automation="auto",mode=mode,missing=missing)
    state=finished(app,rid)
    assert stages(app,rid)==["ocr_agent","ocr_gate"]
    assert '"proof":' not in calls[1]["prompt"]
    assert ("Часть подробностей событий недоступна" in calls[1]["prompt"]) == missing
    if not automatic:
        assert state["decision"]["kind"]=="ocr_decision"
        assert bool(state["decision"]["details"]["gaps"]) == missing
        state=decide(app,rid,state,"close_case")
    assert state["status"]=="done" and state["delivery"]["status"]=="no_defect"
    assert len(calls)==2


def test_rejected_diagnosis_revised_without_rereading_or_promoting_old_result(local,monkeypatch):
    app,rid,calls,reads=launch(local,monkeypatch,
        [diagnosis(),REJECT,diagnosis("confirmed"),PASS,"new context",PASS],automation="auto",research=True)
    state=finished(app,rid)
    assert state["status"]=="done" and (state["delivery"] or {}).get("status")!="no_defect"
    assert stages(app,rid)==["ocr_agent","ocr_gate","ocr_agent","ocr_gate","research","gate"]
    assert len(reads)==1
    assert REJECT["feedback"] in calls[2]["prompt"] and "Diagnosis no_defect" in calls[2]["prompt"]
    assert calls[3]["prompt"].count(REJECT["feedback"]) == 1
    assert "Diagnosis confirmed" in calls[3]["prompt"] and "new context" in calls[5]["prompt"]


def test_reject_limit_and_resume_review_only_latest_diagnosis(local,monkeypatch):
    app,rid,calls,reads=launch(local,monkeypatch,[diagnosis("confirmed"),REJECT,diagnosis(),PASS],retries=0)
    state=finished(app,rid)
    assert state["decision"]["kind"]=="attempt_limit"
    assert state["decision"]["details"]["feedback"]==REJECT["feedback"]
    state=decide(app,rid,state,"extend")
    assert state["decision"]["kind"]=="ocr_decision"
    assert state["decision"]["details"]["diagnosis"]=="no_defect"
    assert stages(app,rid)==["ocr_agent","ocr_gate","ocr_agent","ocr_gate"]
    assert decide(app,rid,state,"accept")["status"]=="done"
    assert len(calls)==4


def test_wrong_processing_id_cannot_be_auto_closed_even_with_a_passing_review(local, monkeypatch):
    answer = dict(diagnosis(), pipeline_run_id=str(uuid4()))
    app, rid, _, _ = launch(local, monkeypatch, [answer, PASS], automation="auto")
    state = finished(app, rid)
    assert state["decision"]["kind"] == "ocr_decision"
    assert stages(app, rid) == ["ocr_agent", "ocr_gate"]


def test_invalid_judge_reply_can_only_retry_or_stop(local,monkeypatch):
    app,rid,calls,reads=launch(local,monkeypatch,[diagnosis(),"bad verdict",PASS],automation="auto")
    state=finished(app,rid)
    assert state["decision"]["kind"]=="operation_failed"
    assert "close_case" not in state["decision"]["actions"]
    assert decide(app,rid,state,"retry")["delivery"]["status"]=="no_defect"
    assert stages(app,rid)==["ocr_agent","ocr_gate","ocr_gate"] and len(reads)==1


def test_reviewer_sequence_and_separate_context_after_operator_continues(local,monkeypatch):
    app,rid,calls,reads=launch(local,monkeypatch,[diagnosis("uncertain"),PASS,PASS,"updated context",PASS,PASS],
                              research=True,reviewers=["judge","second"])
    state=finished(app,rid)
    assert [r["reviewer"] for r in state["decision"]["details"]["ocr_reviews"]]==["judge","second"]
    assert decide(app,rid,state,"accept")["status"]=="done"
    assert stages(app,rid)==["ocr_agent","ocr_gate","ocr_gate","research","gate","gate"]
    assert len(reads)==1

@pytest.mark.parametrize("shared",[True,False])
def test_pi_diagnosis_revision_keeps_executor_and_judge_separate(local,monkeypatch,shared):
    app,pid=local
    alerts(app,pid)
    calls=[]
    replies=iter([diagnosis(),REJECT,diagnosis("uncertain"),PASS])
    def invoke(body,on_event=None):
        calls.append(body)
        if body["id"] == "judge":
            assert on_event.ocr("get_document", {})["text"] == "private-document"
            assert on_event.ocr("get_processing", {})["profile"] == "rtk2"
            assert "get_document" in body["prompt"]
        return dict(status="ok", session_id=body.get("session_id") or f"session-{len(calls)}",
                    text=json.dumps(next(replies)))
    app.pi.catalog={"test":["checker","main","judge"]}
    monkeypatch.setattr(app.pi,"_invoke",invoke)
    monkeypatch.setattr(ocr_source,"_read",lambda *a: [dict(id=UID, profile="rtk2", text="private-document")])
    app.factory.notify(pid,"/trace "+UID)
    task=app.factory.state(pid)["tasks"][0]["task_id"]
    cfg=app.workflow(task)
    enrich=cfg["phases"]["enrich"]
    enrich["model"]="pi/test/main"
    enrich["model_options"]["executor"]["session"]="continue" if shared else "fresh"
    enrich["gate"].update(mode="agent",model="pi/test/judge",max_retries=1)
    rid=app.engine.start(task,cfg)
    state=finished(app,rid)
    assert state["decision"]["kind"]=="ocr_decision"
    assert len(calls)==4
    first,judge,revision,review=calls
    assert "private-document" in first["prompt"] and first["ocrTools"]
    for request in (judge,review):
        assert request["id"]=="judge" and request["ocrTools"] == first["ocrTools"]
        assert request["session_id"]!="session-1" and "private-document" not in request["prompt"]
    assert bool(revision["ocrTools"]) and REJECT["feedback"] in revision["prompt"]
    assert revision["session_id"]==("session-1" if shared else None)
    assert ("private-document" in revision["prompt"])!=shared
    assert decide(app,rid,state,"close_case")["status"]=="done"
    assert len(calls)==4


def test_overridden_rejection_cannot_trigger_automatic_close(local,monkeypatch):
    app,rid,calls,_=launch(local,monkeypatch,[diagnosis(),REJECT],automation="auto",retries=0)
    state=finished(app,rid)
    assert state["decision"]["kind"]=="attempt_limit"
    state=decide(app,rid,state,"accept")
    assert state["decision"]["kind"]=="ocr_decision"
    assert state["decision"]["details"]["ocr_reviews"][0]["verdict"]=="reject"
    assert decide(app,rid,state,"close_case")["status"]=="done"
    assert len(calls)==2


def test_recheck_uses_existing_diagnosis_without_answering_for_owner(local,monkeypatch):
    app,rid,calls,reads = launch(local,monkeypatch,[diagnosis("uncertain"), PASS,
        {"ocr_tool":"get_document","args":{}}, dict(PASS,feedback="checked source"), "context", PASS],research=True)
    state=finished(app,rid)
    assert "recheck_ocr" in state["decision"]["actions"]
    app.engine=Engine(app.store,runner=app.engine.runner)
    after=decide(app,rid,state,"recheck_ocr")
    assert stages(app,rid)==["ocr_agent","ocr_gate","ocr_gate","ocr_gate"]
    assert PASS["feedback"] in calls[2]["prompt"]
    assert "private-document" in calls[3]["prompt"]
    assert len(reads)==2
    assert after["decision"]["kind"]=="ocr_decision"
    assert after["decision"]["decision_id"] != state["decision"]["decision_id"]
    assert after["decision"]["details"]["ocr_reviews"][0]["feedback"]=="checked source"
    with closing(app.store.connect()) as db:
        assert "private-document" not in db.execute("select state_json from runs where run_id=?",(rid,)).fetchone()[0]
        for (payload,) in db.execute("select payload from events where run_id=?",(rid,)):
            assert "private-document" not in payload
    assert decide(app,rid,after,"accept")["status"]=="done"
    assert "checked source" in calls[-2]["prompt"]
    assert "get_document" in calls[-1]["prompt"]
    assert stages(app,rid)[-2:] == ["research","gate"]
