"""Replay a synthetic OCR decision with the worker and local-only fake models."""
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from test_factory import UID, local
from test_factory_reliability import finished
from test_factory_route import proposal
from test_ocr_gate import PASS, REJECT, decide, diagnosis, launch, stages
from wf_composer import ocr_coverage, ocr_source, ocr_tools, review_findings
from wf_composer.config import factory_preset, normalise_config


def source():
    return dict(id=UID, profile="rtk2", text="private-document", fields={"date": {"value":None}},
                events=[dict(snapshot=n,step="fields",at="t"+str(n),omitted=True) for n in (31,19,18,16)])


def page(index, number=0, pages=1, **extra):
    return dict(snapshot=index, at="t"+str(index), step="fields", page=number, pages=pages,
                more_pages=number+1<pages, fields={"date":None,"related":"private-field"}) | extra


def test_recovered_pages_survive_resume_and_do_not_weaken_other_gaps():
    primary=source()
    data={"ocr_report":{}}
    def receive(index, **kwargs):
        ocr_coverage.received(data, primary, index, 0, page(index, **kwargs))
    for n in [31,19,18]:
        receive(n)
    receive(16,pages=2)
    ocr_coverage.assess(data,primary,True)
    data=json.loads(json.dumps(data))
    assert not data["ocr_report"]["proof"] and "16" in data["ocr_report"]["gaps"][0]
    assert "private" not in json.dumps(data)
    for key in ("snapshot", "step", "page", "pages", "more_pages"):
        malformed = page(16, 1, 2)
        del malformed[key]
        ocr_coverage.received(data, primary, 16, 1, malformed)
        assert not data["ocr_report"]["proof"]
    for result in [page(16,1,2,at="wrong"),page(16,1,2,error="missing"),page(16,1,2,more_pages=True),
                   page(16,1,2,fields={}),page(31,1,2),page(16,0,2)]:
        ocr_coverage.received(data,primary,16,1,result)
        assert not data["ocr_report"]["proof"]
    ocr_coverage.received(data,primary,16,1,page(16,1,2))
    assert data["ocr_report"]==dict(proof=True,gaps=[])
    ocr_coverage.assess(data,primary,False)
    assert not data["ocr_report"]["proof"]
    for bad in [dict(primary,truncated=True),dict(primary,more_events=True),
                dict(primary,events=[dict(step="fields",omitted=True)]),
                dict(primary,events=[dict(primary["events"][0],unavailable=True)]),
                dict(primary,events=[dict(primary["events"][0],at="new event")])]:
        ocr_coverage.assess(data,bad,True)
        assert data["ocr_report"]["gaps"] and not data["ocr_report"]["proof"]


def test_other_processing_cannot_fill_missing_pages(monkeypatch):
    first=source()
    first["events"]=first["events"][:1]
    other=str(uuid4())
    data={"ocr_report":{}}
    ocr_coverage.assess(data,first,True)
    def read(store,pid,args):
        return [dict(id=args["ids"][0],profile="rtk2",selection=page(31))]
    monkeypatch.setattr(ocr_source,"_read",read)
    reader=ocr_tools.Investigation(None,"p",first,data=data)
    reader.refs.append(other)
    reader("get_trace",dict(ref=1,snapshot=31))
    assert not data["ocr_report"]["proof"]
    reader("get_trace",dict(ref=0,snapshot=31))
    assert data["ocr_report"]["proof"]


def test_agent_and_judge_share_evidence_without_repeating_large_bodies(monkeypatch):
    original=source()
    original["fields"]["date"]["presence_check"]={"status":"present"}
    cache={}
    data={}
    def read(store,pid,args):
        which=args.get("call")
        if not which:
            selection=dict(calls=[dict(call=1),dict(call=2)],more_pages=False)
        elif which==1:
            selection=dict(call=1,request=dict(messages=[dict(role="user",content="private value "*1000)],
                tools=[dict(function=dict(parameters=dict(properties={"date":dict(description="filing only")}))) ]),
                response=dict(choices=[dict(message=dict(tool_calls=[dict(function=dict(
                    name="final_result",arguments='{"date":null,"other":"private"}'))]))]))
        else:
            selection=dict(call=2,request=dict(state=dict(document="private value "*1400,fields={"date":None}),
                questions={"date":{"instructions":"filing only"}}),response=dict(answers={"date":{"noul":.65}}),
                text_comparison="exact")
        return [dict(id=UID,profile="rtk2",selection=selection)]
    monkeypatch.setattr(ocr_source,"_read",read)
    executor=ocr_tools.Investigation(None,"p",original,cache=cache,data=data)
    assert all("evidence" not in row for row in executor("get_model_calls",{})["calls"])
    pairs=[executor("get_model_calls",dict(call=n)) for n in (1,2)]
    ctx=SimpleNamespace(engine=SimpleNamespace(store=None),task=dict(project_id="p",ocr_run_id=UID),
                        data=data,ocr_cache=cache,state={"ocr_refs":[UID]})
    judge=ocr_tools.reviewer_reader(ctx,"judge")
    monkeypatch.setattr(ocr_source,"_read",lambda *a:pytest.fail("Unexpected SSH read"))
    summary=judge("get_model_calls",{})
    assert "private" not in json.dumps(summary) and judge.last_read["summaries"]==2
    gemini,jev=(row["evidence"] for row in summary["calls"])
    assert gemini["field_instructions"]=={"date":"filing only"}
    assert gemini["tool_results"][0]["field_states"]==dict(date="null",other="non_null")
    assert jev["questions"]["date"]["instructions"]=="filing only" and jev["answers"]["date"]["noul"]==.65
    for i,full in enumerate(pairs,1):
        assert judge("get_model_calls",dict(call=i))["view"]=="summary"
        assert judge("get_model_calls",dict(call=i,page=0))["view"]=="summary"
        assert judge("get_model_calls",dict(call=i,view="full"))==full
        assert judge.last_read["server_reads"]==0 and judge.last_read["view"]=="full"
    for args in ({"view":"full"},{"view":"unknown","call":1},{"view":"summary","call":2,"page":1}):
        assert "error" in judge("get_model_calls",args)
    assert "private" not in json.dumps(data)


def test_paged_pair_never_serves_a_partial_body_as_a_summary(monkeypatch):
    from wf_composer import ocr_exchanges
    monkeypatch.setattr(ocr_exchanges, "_PAGE", 75)
    subject=source()
    private=json.dumps(dict(call=7,request=dict(state=dict(document="private document")),
                            response=dict(answers=dict(date=dict(noul=0.65)))))
    def read(store,pid,args):
        n = args["page"]
        return [dict(id=UID, profile="rtk2", selection=dict(call=7,page=n,pages=2,total_chars=len(private),more_pages=n==0,
                offset=0 if not n else 75,fragment=private[:75] if not n else private[75:]))]
    monkeypatch.setattr(ocr_source,"_read",read)
    reader=ocr_tools.Investigation(None,"p",subject)
    reader.prefer_summary=True
    missing=reader("get_model_calls",dict(call=7))
    assert missing["omitted"] and "fragment" not in missing and "private" not in str(missing)
    pages=[reader("get_model_calls",dict(call=7,view="full",page=i)) for i in range(2)]
    assert "".join(p["fragment"] for p in pages)==private
    brief=reader("get_model_calls",dict(call=7,view="summary"))
    assert brief["answers"]["date"]=={"noul":.65} and "private" not in str(brief)


ADVICE = dict(PASS,findings=True,finding_kind="editorial",feedback="remove a repeated sentence")


@pytest.mark.parametrize("verdict,blocks",[(PASS,False),(REJECT,True),(ADVICE,False),
    (dict(ADVICE,verdict="reject"),True),(dict(ADVICE,finding_kind="mixed"),True),
    (dict(ADVICE,finding_kind="substantive"),True),(dict(PASS,findings=True),True),
    (dict(PASS,finding_kind="substantive"),True),(dict(ADVICE,feedback=""),True)])
def test_only_explicit_editorial_advice_is_nonblocking(verdict,blocks):
    assert review_findings.blocks(verdict) is blocks


def test_only_valid_deciders_round_trip():
    for value in ("human","auto","agent","inherit","invalid"):
        config=factory_preset("standard")
        config["phases"]["enrich"]["settings"]["route_decider"]=value
        if value=="invalid":
            with pytest.raises(ValueError):
                normalise_config(config)
        else:
            assert normalise_config(config)["phases"]["enrich"]["settings"]["route_decider"]==value


@pytest.mark.parametrize("mode,policy,choice,expected",[
    ("human","auto","accept","waiting"),("auto","manual",None,"auto"),
    ("agent","manual","accept","agent"),("agent","auto","human","waiting"),
    ("agent","manual",None,"waiting"),("agent","manual","invalid","waiting"),
    ("inherit","manual",None,"waiting"),("inherit","auto",None,"auto")])
def test_route_owner_and_fallback(local,monkeypatch,mode,policy,choice,expected):
    check=dict(ADVICE,route="model_error")
    if choice:
        check.update(route_decision=choice)
    replies=[diagnosis(),ADVICE,"context",ADVICE,proposal("model_error","no_defect"),check]
    app,rid,calls,_=launch(local,monkeypatch,replies,downstream=("plan",),automation=policy,
                            research=True,route_decider=mode)
    state=finished(app,rid)
    assert stages(app,rid)==["ocr_agent","ocr_gate","research","gate","route","route_gate"]
    assert ("route_decision" in calls[-1]["prompt"])==(mode=="agent")
    assert "finding_kind" in calls[1]["prompt"] and "editorial" in calls[3]["prompt"]
    assert not state["routing"]["blockers"]
    if expected=="waiting":
        assert state["decision"]["actions"]==["investigate","observe"]
        state=decide(app,rid,state,"observe")
        expected="human"
    assert state["status"]=="done" and state["routing"]["decided_by"]==expected
    assert state["delivery"]["status"]=="observe" and len(calls)==6


def test_judge_can_request_one_targeted_round(local,monkeypatch):
    pair=[proposal("normal","no_defect"),dict(PASS,route="normal",route_decision="investigate")]
    app,rid,calls,_=launch(local,monkeypatch,[diagnosis(),PASS,*pair,*pair],
                            downstream=("plan",),route_decider="agent")
    state=finished(app,rid)
    assert state["decision"]["kind"]=="factory_route" and state["routing"]["round"]==2
    assert stages(app,rid).count("route_research")==1 and len(calls)==6


@pytest.mark.parametrize("omit,review,expected",[(False,ADVICE,"done"),(True,ADVICE,"done"),
                                                 (False,dict(ADVICE,finding_kind="substantive"),"waiting")])
def test_observe_after_retrieving_omitted_pages(local,monkeypatch,omit,review,expected):
    def read(store,pid,args):
        if "snapshot" in args:
            return [dict(id=UID,profile="rtk2",selection=page(args["snapshot"]))]
        return [source()]
    requests=[dict(ocr_tool="get_trace",args={"snapshot":n}) for n in (31,19,18,16)]
    if omit:
        requests.pop()
    calls=[*requests,diagnosis(),review,proposal("model_error","no_defect"),dict(PASS,route="model_error")]
    app,rid,_,_=launch(local,monkeypatch,calls,reader=read,downstream=("plan",),route_decider="auto")
    state=finished(app,rid)
    assert state["status"]==expected
    if expected=="done":
        assert state["delivery"]["status"]=="observe"
    else:
        assert state["decision"]["kind"]=="factory_route"
        assert state["decision"]["details"]["manual_reasons"]


@pytest.mark.parametrize("verdict",[dict(PASS,findings=True),dict(PASS,findings=True,finding_kind="substantive"),
                                   dict(REJECT,finding_kind="editorial")])
def test_agent_cannot_grant_a_blocked_route(local,monkeypatch,verdict):
    answers=[diagnosis(),PASS,proposal("model_error","no_defect"),
             dict(verdict,route="model_error",route_decision="accept")]
    app,rid,_,_=launch(local,monkeypatch,answers,downstream=("plan",),route_decider="agent")
    state=finished(app,rid)
    assert state["routing"]["blockers"]
    assert state["decision"]["actions"]==["investigate","inconclusive"]

@pytest.mark.parametrize("mode", ["agent", "auto", "human"])
def test_uncertain_diagnosis_is_resolved_by_reviewed_route_evidence(local, monkeypatch, mode):
    initial = dict(verdict="uncertain", summary="Could not verify the actual input")
    route = dict(proposal("model_error", "no_defect"), new_evidence="Compared the original request with the profile")
    check = dict(PASS, route="model_error", route_decision="accept")
    responses = [diagnosis(), REJECT, initial, PASS, "checked context", PASS, route, check]
    app, rid, calls, _ = launch(local, monkeypatch, responses, research=True,
                                downstream=("plan",), route_decider=mode)
    state = finished(app, rid)
    assert state["routing"]["proof_source"] == "route"
    assert stages(app, rid) == ["ocr_agent", "ocr_gate", "ocr_agent", "ocr_gate", "research", "gate", "route", "route_gate"]
    assert all("Способ проверки выбери" in call["prompt"] for call in calls[:4])
    assert "Не отклоняй no_defect или uncertain" in calls[1]["prompt"]
    assert "какие пробелы влияют" in calls[-1]["prompt"]
    if mode == "human":
        assert state["decision"]["actions"] == ["investigate", "observe"]
        state = decide(app, rid, state, "observe")
    assert state["status"] == "done" and state["delivery"]["status"] == "observe"
    assert state["routing"]["decided_by"] == mode
    events = app.engine.events(rid)
    assert [e["payload"]["verdict"] for e in events if e["kind"] == "ocr_diagnosis"] == ["no_defect", "uncertain"]
    assert [e["payload"]["proof_source"] for e in events if e["kind"] == "route_checked"] == ["route"]
    assert len(calls) == 8


@pytest.mark.parametrize("problem", ["gaps", "wrong_source", "wrong_proposal", "no_update", "duplicate_facts", "missing_pair",
                                     "rejected", "finding", "no_accept", "confirmed", "invalid_initial_proof"])
def test_judge_assesses_evidence_but_cannot_override_identity_or_approval(local, monkeypatch, problem):
    initial = dict(verdict="uncertain", summary="Unverified model input")
    route = dict(proposal("model_error", "no_defect"), new_evidence="Retrieved the missing actual model request")
    check = dict(PASS, route="model_error", route_decision="accept")
    if problem == "wrong_source":
        initial["pipeline_run_id"] = str(uuid4())
    elif problem == "wrong_proposal":
        route["pipeline_run_id"] = str(uuid4())
    elif problem == "no_update":
        route.pop("new_evidence")
    elif problem == "duplicate_facts":
        route["evidence"] = ["Two retries", "  two  retries. "]
    elif problem == "missing_pair":
        route.pop("model_evidence")
    elif problem == "rejected":
        check.update(REJECT)
    elif problem == "no_accept":
        check.pop("route_decision")
    elif problem == "confirmed":
        initial["verdict"] = "confirmed"
    elif problem == "invalid_initial_proof":
        initial["verdict"] = "no_defect"
    verdict = dict(PASS, findings=True, finding_kind="substantive") if problem == "finding" else PASS
    app, rid, _, _ = launch(local, monkeypatch, [initial, verdict, route, check], downstream=("plan",),
                            route_decider="agent", missing=problem == "gaps")
    state = finished(app, rid)
    if problem in {"gaps", "no_update", "duplicate_facts", "missing_pair", "confirmed", "invalid_initial_proof"}:
        assert state["status"] == "done"
        assert state["routing"]["outcome"] == "observe"
        assert state["routing"]["decided_by"] == "agent"
        assert "plan" not in stages(app, rid)
        return
    assert state["status"] == "waiting" and state["decision"]["kind"] == "factory_route"
    assert state["routing"]["blockers"] or state["decision"]["details"]["manual_reasons"]
    assert "plan" not in stages(app, rid)


def test_route_proof_tracks_primary_selection_and_all_required_pages():
    primary = source()
    data = {"ocr_report": {}, "ocr_limits": {"refs": [UID]}}
    ocr_coverage.assess(data, primary, False)
    for n in (31, 19, 18):
        ocr_coverage.received(data, primary, n, 0, page(n))
    assert not ocr_coverage.complete_source(data, UID)
    ocr_coverage.received(data, primary, 16, 0, page(16))
    assert ocr_coverage.complete_source(data, UID) and not data["ocr_report"]["proof"]
    assert not ocr_coverage.complete_source(data, str(uuid4()))
    data["ocr_limits"]["refs"].insert(0, str(uuid4()))
    assert not ocr_coverage.complete_source(data, UID)


def test_bundled_enrich_reviewer_limits_examples_to_confirmed_product_defects():
    from pathlib import Path
    example = Path(__file__).parents[1] / "examples/ocr-monitoring.workflow.json"
    reviewer = json.loads(example.read_bytes())["prompts"]["enrich"]["reviewer"]
    assert "только для воспроизводимого дефекта продукта (confirmed)" in reviewer
    assert "Потребуй доказательства на синтетических примерах" not in reviewer
