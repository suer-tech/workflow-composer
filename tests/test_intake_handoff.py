from contextlib import closing
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

import test_factory
from test_factory_route import start
from test_ocr_gate import decide
from wf_composer import factory_context, factory_ledger, ocr_tools
from wf_composer.engine_context import Suspend
from wf_composer.pipeline import Engine

UID,local = test_factory.UID,test_factory.local

def test_supplements_full_archive_and_confirm_only_the_executed_version(local):
    app, pid = local
    task_id = "offline"
    state = {"factory":{"source":"ocr"}, "seen_supplements":1000, "artifacts":{"":{}}}
    ctx = SimpleNamespace(engine=app.engine, state=state, item={}, task=dict(id=task_id, project_id=pid,
                          prompt="primary"), checkpoint=lambda *a:None, sid=None,phase="enrich")
    def send(text, evidence=UID):
        with app.store.transaction() as db:
            return factory_ledger.event(db,pid,"supplement",text,task=task_id,evidence=evidence)
    def archive(name, body):
        state["artifacts"][""][name] = name
        versions.append(json.loads(body))
    versions = []
    ctx.artifact = archive
    second = str(uuid4())
    send("first-" + "x " * 5400 + "-end",second)
    for i in range(12):
        last = send("notice-"+str(i))
    layer, = factory_context.history_layers(ctx)
    assert len(versions[0])==13 and "-end" in layer["text"] and "notice-11" in layer["text"]
    assert "intake_receipt" not in state
    factory_context.delivered(ctx,"missing","executor","route")
    assert "intake_receipt" not in state
    ctx.item["intake_turns"]={"ok/0":dict(through=last,call_id="c"),"judge/0":dict(through=last)}
    factory_context.delivered(ctx,"judge","reviewer","gate")
    assert "intake_receipt" not in state
    later = send("late evidence")
    factory_context.delivered(ctx,"ok","executor","route")
    assert state["intake_receipt"]["through"]==last
    layer, = factory_context.history_layers(ctx)
    assert "late evidence" in layer["text"] and "notice-11" not in layer["text"]
    assert len(versions[1])==14
    reader = ocr_tools.Investigation(app.store,pid,{"id":UID})
    factory_context.link_documents(ctx,reader)
    assert reader.refs == [UID,second]
    def suspended(*args):
        raise Suspend()
    ctx.ask = suspended
    with pytest.raises(Suspend):
        factory_context.confirm_late_evidence(ctx)
    assert state["intake_receipt"]["through"]==last
    offered=[]
    ctx.ask=lambda *a:offered.append(a[-1]["text"])
    factory_context.confirm_late_evidence(ctx)
    assert len(offered)==1 and "late evidence" in offered[0] and "notice-11" not in offered[0]
    assert state["intake_receipt"]["through"]==later


def test_real_ocr_route_reopen_sends_late_evidence_and_links_it_to_call(local, monkeypatch):
    from test_factory_route import proposal, PASS
    next_proposal=proposal("model_error","no_defect") | {"new_evidence":"new information verified"}
    app,rid,state=start(local,monkeypatch,extra=[next_proposal,dict(PASS,route="model_error")])
    pid=local[1]
    result=app.factory.notify(pid,"/trace "+UID+"\n"+"extra "*1580+"last detail","late-1")
    assert result["status"]=="supplement"
    app.engine = Engine(app.store,runner=app.engine.runner)
    final=decide(app,rid,state,"investigate")
    assert final["decision"]["kind"]=="factory_route"
    with closing(app.store.connect()) as db:
        data=json.loads(db.execute("SELECT state_json FROM runs WHERE run_id=?",(rid,)).fetchone()[0])
        event=db.execute("SELECT id FROM factory_events WHERE status='supplement' AND task_id=?",
                         (data["task"]["id"],)).fetchone()[0]
        receipt = data["intake_receipt"]
        assert receipt["through"] == event and receipt["agent"]=="executor"
        body=db.execute("""SELECT payload FROM events WHERE run_id=? AND kind='call_started'
                           AND json_extract(payload,'$.call_id')=?""",(rid, receipt["call_id"])).fetchone()[0]
        assert "last detail" in body
    assert "intake.json" in data["artifacts"][""]
    assert decide(app,rid,final,"observe")["status"]=="done"
