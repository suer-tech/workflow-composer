"""Offline end-to-end decisions. No production data or live model."""
from contextlib import closing
import json
import subprocess

import pytest

from test_factory import local, UID
from test_factory_reliability import finished
from test_ocr_gate import launch, diagnosis, decide, PASS, REJECT, stages
from wf_composer import factory_evidence, factory_stats
from wf_composer.pipeline import Engine


def proposal(route, verdict="confirmed"):
    return dict(route=route, diagnosis=verdict, reason="checked the submission rule",
                evidence=["the rule requires a submission","the source contains only receipt"],
                expected="only submission", actual="receipt accepted", location="file.py:17",
                test_gap="mock covers retry, not classification", reproduction="small synthetic input",
                version_check="compared profile and input", model_evidence="trace request and raw output", missing="model input")


def start(local,monkeypatch,route="investigate",verdict="uncertain",*,extra=(),judge=PASS,**kwargs):
    replies=[diagnosis(verdict),PASS,proposal(route,verdict),dict(judge,route=route),*extra]
    app,rid,calls,reads=launch(local,monkeypatch,replies,downstream=("architect","plan"),**kwargs)
    state=finished(app,rid)
    assert (state.get("decision") or {}).get("kind")!="operation_failed", state.get("decision")
    return app,rid,state


def test_unknown_does_not_authorize_changes_and_resume_only_rechecks_route(local,monkeypatch):
    next_proposal=proposal("model_error","no_defect") | {"new_evidence":"checked input and response"}
    app,rid,s=start(local,monkeypatch,extra=[next_proposal,dict(PASS,route="model_error")])
    d=s["decision"]
    assert d["kind"]=="factory_route" and d["actions"]==["investigate","inconclusive"]
    with pytest.raises(ValueError,match="Unavailable"):
        app.engine.decide(rid,d["decision_id"],d["revision"],"develop")
    assert stages(app,rid)==["ocr_agent","ocr_gate","route","route_gate"]
    app.engine=Engine(app.store,runner=app.engine.runner)
    s=decide(app,rid,s,"investigate")
    assert s["decision"]["actions"]==["investigate","observe"]
    s=decide(app,rid,s,"observe")
    assert s["status"]=="done" and s["delivery"]["status"]=="observe"
    assert stages(app,rid)==["ocr_agent","ocr_gate","route","route_gate","route_research","route_gate"]
    assert {"route.md","summary_report.md"} <= {a["name"] for a in s["artifacts"]}
    stats=factory_stats.overview(app.store,local[1])
    assert stats["counts"]==dict(runs=1,cases=1,observed=1,development=0,pending=0)
    assert stats["groups"][0]["model_errors"]==1
    with closing(app.store.connect()) as db:
        data=str(tuple(db.execute("SELECT * FROM factory_observations").fetchone()))
        assert not any(t in data for t in (UID,"private-field","private-document","checked the submission"))
    assert factory_stats.overview(app.store,"other")["counts"]["cases"]==0


@pytest.mark.parametrize("route,architect",[("local",False),("prompt",False),("architecture",True)])
def test_development_only_after_explicit_reviewed_choice(local,monkeypatch,route,architect):
    app,rid,s=start(local,monkeypatch,route,"confirmed",extra=["accepted design","accepted plan"])
    assert "develop" in s["decision"]["actions"]
    s=decide(app,rid,s,"develop")
    assert s["status"]=="done", s.get("decision")
    assert ("architect" in stages(app,rid))==architect and "plan" in stages(app,rid)
    assert factory_stats.overview(app.store,local[1])["counts"]["development"]==1


@pytest.mark.parametrize("route,verdict,judge",[("local","uncertain",PASS),("local","confirmed",REJECT),
        ("local","confirmed",dict(PASS,findings=True)),("already_fixed","no_defect",PASS)])
def test_no_bypass_when_auto_or_judge_lacks_proof(local,monkeypatch,route,verdict,judge):
    app,rid,s=start(local,monkeypatch,route,verdict,judge=judge,automation="auto")
    assert s["decision"]["actions"]==["investigate","inconclusive"] and s["routing"]["blockers"]
    s=decide(app,rid,s,"inconclusive")
    assert s["delivery"]["status"]=="inconclusive" and "plan" not in stages(app,rid)


@pytest.mark.parametrize("route,diagnosis,outcome",[("normal","no_defect","no_defect"),("diagnostics","uncertain","diagnostics")])
def test_auto_report_without_plan(local,monkeypatch,route,diagnosis,outcome):
    app,rid,s=start(local,monkeypatch,route,diagnosis,automation="auto")
    assert s["status"]=="done" and s["delivery"]["status"]==outcome and "plan" not in stages(app,rid)


def test_route_includes_judge_note_once_in_both_roles_and_investigation(local,monkeypatch):
    note = "keep this advisory exactly once"
    advisory = dict(PASS,findings=True,feedback=note)
    turn = [proposal("investigate","uncertain"),dict(PASS,route="investigate")]
    app,rid,calls,_=launch(local,monkeypatch,[diagnosis("uncertain"),PASS,"new context",advisory,*turn,*turn],
                           research=True,downstream=("plan",))
    state=finished(app,rid)
    assert state["decision"]["kind"]=="factory_route"
    state=decide(app,rid,state,"investigate")
    assert state["decision"]["kind"]=="factory_route"
    assert stages(app,rid)[-4:]==["route","route_gate","route_research","route_gate"]
    assert [str(call["prompt"]).count(note) for call in calls[-4:]]==[1,1,1,1]


def test_paused_old_comparison_refreshes_only_on_new_investigation(local,monkeypatch):
    legacy=dict(available=True,compared=0,unreadable=9,matching=0)
    current=dict(available=True,read=9,compared=9,unreadable=0,matching=0,different=9)
    samples=iter([legacy,current])
    monkeypatch.setattr(factory_evidence,"gather",lambda ctx:{"similar":next(samples)})
    pair=[proposal("diagnostics","uncertain"),dict(PASS,route="diagnostics")]
    app,rid,calls,_=launch(local,monkeypatch,[diagnosis("uncertain"),PASS,*pair,*pair],
                           downstream=("plan",))
    state=finished(app,rid)
    assert state["decision"]["details"]["comparison"]["similar"]==legacy
    app.engine=Engine(app.store,runner=app.engine.runner)
    state=decide(app,rid,state,"investigate")
    assert state["decision"]["details"]["comparison"]["similar"]==current
    assert [e["payload"]["similar"] for e in app.engine.events(rid)
            if e["kind"]=="route_evidence"]==[legacy,current]
    assert all("get_model_calls" in call["prompt"] for call in calls[-2:])


def test_same_profile_signals_are_not_model_errors(monkeypatch):
    from types import SimpleNamespace
    from uuid import uuid4
    from wf_composer import ocr_source
    rows=[dict(id=str(uuid4()),profile="rtk2" if i<3 else "other",
               signal=dict(null=True,retries=i,presence="present")) for i in range(1,4)]
    requests=[]
    def read(store,pid,args):
        requests.append(args)
        return rows+[rows[0]]
    monkeypatch.setattr(ocr_source,"_read",read)
    ctx=SimpleNamespace(state=dict(ocr_refs=[UID,rows[0]["id"],rows[1]["id"]]),task=dict(project_id="p",ocr_run_id=UID),
                        engine=SimpleNamespace(store=None))
    assert factory_evidence.similar(ctx,"rtk2","a",dict(null=True,presence="present",retries=1)) == dict(
        available=True,read=2,compared=2,matching=1,different=1,incomplete=0,unreadable=0,
        presence={"present":2},filled=0,field="a")
    assert len(requests)==1 and not requests[0]["similar"] and requests[0]["signal_field"]=="a"
    assert requests[0]["ids"] == ctx.state["ocr_refs"][1:]
    assert ctx.state["ocr_refs"]==[UID,rows[0]["id"],rows[1]["id"]]


def test_git_applicability(tmp_path):
    def git(*args):
        return subprocess.check_output(["git","-c","user.name=Test","-c","user.email=t@example.org",
                    *args],cwd=tmp_path,text=True).strip()
    git("init","-q")
    git("commit","--allow-empty","-qm","first")
    first=git("rev-parse","HEAD")
    (tmp_path/"field.py").write_text("v2")
    git("add","field.py")
    git("commit","-qm","next")
    base=git("rev-parse","HEAD")
    assert factory_evidence.compare(tmp_path,[first[:12]],base)["changed"]==["field.py"]
    assert factory_evidence.commit_in_base(tmp_path,first[:12],base)
    assert not factory_evidence.commit_in_base(tmp_path,base,first)
    assert not factory_evidence.commit_in_base(tmp_path,"HEAD",base)

def test_old_cases_count_once_and_cannot_start_tests_on_uncertain_diagnosis(local, monkeypatch):
    from wf_composer.engine_storage import dump, tx
    from wf_composer.pipeline import item
    app,rid,s=start(local,monkeypatch)
    with tx(app.store) as db:
        state=json.loads(db.execute("SELECT state_json FROM runs WHERE run_id=?",(rid,)).fetchone()[0])
        for key in ("routing","route_facts"):
            state.pop(key,None)
        state["decision"].update(kind="check_scope",actions=["isolated_checks"])
        state["artifacts"][""]["plan.md"]="old/plan.md"
        state["queue"]=[item("test_first"),item("complete")]
        db.execute("UPDATE runs SET phase='test_first',state_json=? WHERE run_id=?",(dump(state),rid))
        db.execute("""INSERT INTO runs SELECT 'older',task_id,project_id,workspace,base_sha,'enrich',NULL,'done',
            revision,config_json,state_json,'2020-01-01',updated_at FROM runs WHERE run_id=?""",(rid,))
        db.execute("""INSERT INTO events(run_id,kind,payload,created_at)
                      VALUES('older','ocr_diagnosis','{"verdict":"no_defect"}','2020-01-01')""")
        db.execute("DROP TABLE factory_observations")
        factory_stats.install(db)
        factory_stats.install(db)
    stats=factory_stats.overview(app.store,local[1])
    assert stats["counts"]["cases"]==1 and stats["counts"]["runs"]==2
    assert stats["groups"][0]["uncertain"]==1
    assert stats["rows"][1]["position"]==2 and stats["rows"][1]["diagnosis"]=="no_defect"
    s=app.engine.state(rid)
    assert s["decision"]["actions"]==["review_route"]
    d=s["decision"]
    with pytest.raises(ValueError,match="Unavailable"):
        app.engine.decide(rid,d["decision_id"],d["revision"],"isolated_checks")
    calls=iter([proposal("investigate","uncertain"),dict(PASS,route="investigate")])
    app.engine.runner=lambda **kwargs:dict(text=json.dumps(next(calls)),status="ok",session_id="judge")
    s=decide(app,rid,s,"review_route")
    assert s["decision"]["kind"]=="factory_route",s["decision"]
    assert {a["name"]:a["path"] for a in s["artifacts"]}["previous-plan.md"]=="old/plan.md"
    assert s["decision"]["actions"]==["investigate","inconclusive"]
    assert stages(app,rid).count("ocr_agent")==1
    s=decide(app,rid,s,"inconclusive")
    assert s["status"]=="done" and "tests" not in stages(app,rid)


def test_one_bounded_automatic_investigation(local,monkeypatch):
    app,rid,s=start(local,monkeypatch,automation="auto",extra=[
        proposal("investigate","uncertain"),dict(PASS,route="investigate")])
    assert s["status"]=="done" and s["delivery"]["status"]=="inconclusive"
    assert stages(app,rid).count("route_research")==1

def test_manual_decision_can_use_judge_acceptance_without_filling_every_field(local,monkeypatch):
    partial=proposal("prompt")
    del partial["model_evidence"],partial["reproduction"]
    app,rid,calls,_=launch(local,monkeypatch,[diagnosis("confirmed"),PASS,partial,dict(PASS,route="prompt")],
                           downstream=("plan",))
    s=finished(app,rid)
    assert s["decision"]["actions"]==["investigate","develop"]
    assert not s["routing"]["blockers"] and len(calls)==4


def test_history_import_limits_facts():
    import sqlite3
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE events(id INTEGER PRIMARY KEY,run_id,kind,payload)")
        data={"verdict":"uncertain","observations":{"event_revisions":["abc1234","bad-revision"],
            "field_checks":{"a":{"issue":True,"presence":"present","null":False,"value":"secret",
                "retries":1,"threshold":0.6,"probability":0.65,"private":"test"},
                "b":{"issue":"x","retries":"many","presence":"free text","probability":100}}}}
        request=dict(stage="ocr_gate",parts=[dict(label="Результат фазы",source="Диагностика OCR",text=json.dumps(data))])
        db.execute("INSERT INTO events VALUES(1,'r','call_started',?)",(json.dumps(dict(request=request)),))
        result=factory_stats.legacy_facts(db,"r","uncertain")
        assert result==dict(event_revisions=["abc1234"],field_checks={"a":dict(issue=True,null=False,
                            retries=1,threshold=0.6,probability=0.65,presence="present")})
        assert factory_stats.legacy_facts(db,"r","confirmed")=={}


def test_only_judge_retry_after_invalid_route_reply(local,monkeypatch):
    app,rid,calls,_=launch(local,monkeypatch,[diagnosis("confirmed"),PASS,proposal("local"),
        dict(PASS,route="normal"),dict(PASS,route="local")],downstream=("plan",))
    s=finished(app,rid)
    assert s["decision"]["kind"]=="operation_failed" and "develop" not in s["decision"]["actions"]
    s=decide(app,rid,s,"retry")
    assert "develop" in s["decision"]["actions"]
    assert stages(app,rid)==["ocr_agent","ocr_gate","route","route_gate","route_gate"]


def test_no_defect_auto_close_is_in_statistics_even_without_other_phases(local,monkeypatch):
    app,rid,_,_=launch(local,monkeypatch,[diagnosis(),PASS],automation="auto")
    assert finished(app,rid)["status"]=="done"
    assert factory_stats.overview(app.store,local[1])["rows"][0]["outcome"]=="close_case"


@pytest.mark.parametrize("mode,judge,expected", [
    ("agent", dict(PASS, route_decision="accept"), "done"),
    ("auto", PASS, "done"),
    ("agent", dict(PASS, route_decision="human"), "waiting"),
    ("human", PASS, "waiting"),
])
def test_one_decisive_fact_can_authorize_work_despite_irrelevant_gaps(local, monkeypatch, mode, judge, expected):
    proposed = dict(route="local", diagnosis="confirmed", reason="The recorded input is sufficient",
                    evidence=["Reproduced the exact fault on the current revision"])
    answers = [diagnosis("uncertain"), PASS, proposed, dict(judge, route="local"), "plan produced"]
    app, rid, calls, _ = launch(local, monkeypatch, answers, downstream=("plan",),
                                missing=True, route_decider=mode)
    state = finished(app, rid)
    assert state["status"] == expected, state.get("decision")
    assert not state["routing"]["blockers"]
    assert "Часть подробностей событий недоступна" in calls[3]["prompt"]
    assert "какие пробелы влияют" in calls[3]["prompt"]
    assert "replay_calls" not in calls[3]["prompt"]
    assert ("plan" in stages(app, rid)) == (expected == "done")
    if expected == "done":
        assert state["routing"]["outcome"] == "develop"
        assert state["routing"]["decided_by"] == mode
        files = {a["name"]: a["path"] for a in state["artifacts"]}
        from pathlib import Path
        root = Path(state["workspace"])
        route = (root/files["route.md"]).read_text("utf8")
        versions = [e["payload"]["version"] for e in app.engine.events(rid)
                    if e["kind"] == "artifact" and e["payload"]["name"] == "context_pack.md"]
        assert versions[-1] in route and "context_pack.md" in route
        diagnosis_text = (root/files["diagnosis.md"]).read_text("utf8")
        assert "Часть подробностей событий недоступна" in diagnosis_text
        assert calls[4]["prompt"].count(route.strip()) == 1
        assert calls[4]["prompt"].count("Reproduced the exact fault on the current revision") == 1
        assert stages(app, rid).count("route") == 1
        assert "route_research" not in stages(app, rid)
    else:
        assert state["decision"]["kind"] == "factory_route"


def test_reviewer_can_request_more_evidence_even_when_rejecting_first_draft(local, monkeypatch):
    draft = proposal("local")
    revise = dict(REJECT, route="local", route_decision="investigate",
                  issues=["Check the request variant", "Compare the persisted response"])
    final = dict(PASS, route="local", route_decision="accept")
    replies = [diagnosis("confirmed"), PASS, draft, revise, draft, final, "reviewed plan"]
    app, rid, calls, _ = launch(local, monkeypatch, replies, downstream=("plan",), route_decider="agent")
    state = finished(app, rid)
    assert state["status"] == "done", state.get("decision")
    assert stages(app, rid).count("route_research") == 1
    assert calls[4]["prompt"].count(REJECT["feedback"]) == 1
    assert all(issue in calls[4]["prompt"] for issue in revise["issues"])


def test_judge_accepting_investigation_requests_follow_up_without_a_human(local, monkeypatch):
    draft = proposal("investigate", "uncertain")
    draft["evidence"] = [f"source {i}" for i in range(6)] + [{"trace":"x" * 1220 + " decisive evidence"}]
    replies = [diagnosis("uncertain"), PASS, draft,
               dict(PASS, route="investigate", route_decision="accept"),
               proposal("normal", "no_defect"), dict(PASS, route="normal", route_decision="accept")]
    app, rid, calls, _ = launch(local, monkeypatch, replies, downstream=("plan",), route_decider="agent")
    state = finished(app, rid)
    assert "decisive evidence" in calls[3]["prompt"]
    assert state["status"] == "done", state.get("decision")
    assert stages(app, rid).count("route_research") == 1
    assert state["routing"]["outcome"] == "close_case"
    assert state["routing"]["decided_by"] == "agent"
