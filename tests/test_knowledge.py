from contextlib import closing
import json
from pathlib import Path
import time

import pytest

from wf_composer import knowledge, projects, ocr_source
from wf_composer.config import factory_preset
from wf_composer.server import create_server


def rule(key="billing", mode="topic", text="Price must be in cents.",category="implementation"):
    return dict(id=key, title="Test "+key, mode=mode, category=category, text=text, sources=["src/service.py#amount"])


@pytest.fixture
def local(tmp_path):
    with create_server(tmp_path/"data", port=0) as server:
        app=server.app
        root=tmp_path/"project"
        pid=projects.open_project(app.store,root)["id"]
        (root/"src").mkdir()
        (root/"src/service.py").write_text("def amount(): return 42")
        yield app,pid,root


def test_ocr_template_keeps_reuse_as_an_owner_requirement(tmp_path):
    template = Path(__file__).parents[1] / "examples/ocr-knowledge.json"
    rules = json.loads(template.read_text("utf8"))["rules"]
    saved = knowledge.save(tmp_path, {"revision": knowledge.describe(tmp_path)["revision"], "rules": rules})
    key = "reuse-domain-logic"
    reuse = next(item for item in saved["rules"] if item["id"] == key)
    assert reuse["category"] == "requirement" and reuse["mode"] == "always"
    assert reuse["sources"] == ["PROJECT-OWNER#" + key]
    assert key not in saved["changed"] and not saved["skipped"]
    prompt = knowledge.instructions(knowledge.snapshot(tmp_path))
    assert prompt.count(reuse["text"]) == 1


def test_project_knowledge_storage(local):
    app,pid,root=local
    url=["projects",pid,"knowledge"]
    (root/"AGENTS.md").write_text("- **Price** must be in cents.")
    book=app.route(url,{},None,False)
    with pytest.raises(ValueError,match="AGENTS.md"):
        app.route(url,{},dict(revision=book["revision"],rules=[rule()]),True)
    with pytest.raises(ValueError,match="источников"):
        knowledge.save(root,dict(revision=book["revision"],rules=[dict(rule(),sources=["../secret"])]))
    record=rule(text="Do not merge lines with different currencies.")
    saved=app.route(url,{},dict(revision=book["revision"],rules=[record]),True)
    assert app.route(url,{},None,False)["rules"]==[record]
    with pytest.raises(ValueError,match="изменились"):
        knowledge.save(root,dict(revision=book["revision"],rules=[]))
    (root/"AGENTS.md").write_text("1. "+record["text"])
    assert "billing" in knowledge.describe(root)["skipped"]
    assert not knowledge.snapshot(root)["rules"]
    assert not app.route(["projects",projects.open_project(app.store,root.parent/"other")["id"],"knowledge"],{},None,False)["rules"]
    with pytest.raises(ValueError):
        knowledge.save(root,dict(revision=saved["revision"],rules=[]))


def test_legacy_and_external_link(local):
    _,_,root=local
    folder=root/".wf-composer/kb"
    (folder/"domain.md").write_text("Keep legacy rules")
    (root/"AGENTS.md").write_text("Do not touch this document.")
    (folder/"guide.md").write_text("Do not touch this document.\nA separate constraint.")
    info=knowledge.instructions(knowledge.snapshot(root))
    assert "Keep legacy rules" in info and "separate constraint" in info and "Do not touch" not in info
    protected=root/"AGENTS.md"
    (folder/knowledge.NAME).hardlink_to(protected)
    with pytest.raises(ValueError):
        knowledge.describe(root)


def test_proposals_readonly_and_approval(local):
    app,pid,root=local
    (root/"AGENTS.md").write_text("Price must be in cents.")
    (root/".env").write_text("API_KEY=notreal")
    (root/"private.md").write_text("API_KEY=notreal")
    (root/"logs").mkdir()
    (root/"logs/events.md").write_text("Not a rule")
    original=rule("money","always","Add up all the currency fields.")
    updated=rule("money","always","Add up currency fields of the same unit only.")
    book=knowledge.save(root,dict(revision=knowledge.describe(root)["revision"],rules=[original]))
    def runner(**kw):
        cwd=kw["workspace"]
        assert not kw["writable"] and cwd!=root
        assert (cwd/"src/service.py").is_file() and (cwd/"AGENTS.md").is_file()
        assert not any((cwd/name).exists() for name in (".env","private.md","logs",".wf-composer"))
        assert original["text"] in kw["prompt"]
        assert kw["prompt"].count("менее 10%") == 1 and "долю k/n" in kw["prompt"]
        assert knowledge.POLICY in kw["prompt"] and "только implementation" in kw["prompt"]
        return dict(status="ok",text=json.dumps(dict(rules=[rule(),updated,dict(rule("bad"),sources=["no.py"])])))
    app.engine.runner=runner
    data=app.route(["projects",pid,"knowledge-proposal"],{},dict(revision=book["revision"],model="cli/default"),True)
    assert data["rules"]==[updated] and len(data["skipped"])==2
    assert knowledge.describe(root)==book
    assert knowledge.save(root,dict(revision=book["revision"],rules=data["rules"]))["rules"]==[updated]


def wait(app,rid):
    for _ in range(400):
        state=app.engine.state(rid)
        if state["status"]!="running":
            assert state["status"]=="done",str(state)[:700]
            return state
        time.sleep(.025)
    pytest.fail("worker did not finish")


def setup(root):
    rules=[rule("scope","always","Do not change existing payment routes.","requirement"),
           rule(),rule("extra","topic","Unused rule body.","recommendation")]
    return knowledge.save(root,dict(revision=knowledge.describe(root)["revision"],rules=rules))


def test_ocr_kb_tool_snapshot_and_shared_history(local,monkeypatch):
    app,pid,root=local
    book=setup(root)
    template=json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_text("utf8"))
    cfg=template["config"]
    for k,v in cfg["phases"].items():
        v["enabled"]=k=="enrich"
    phase=cfg["phases"]["enrich"]
    phase.update(model="pi/test/main")
    phase["settings"].update(use_kb=True,code_research=True)
    template["options"]["mode"]="create"
    app.factory.save(pid,template,importing=True)
    app.factory.control(pid,dict(action="start"))
    run="00000000-0000-4000-8000-000000000033"
    monkeypatch.setattr(ocr_source,"_read",lambda *a:[dict(id=run,profile="p",text="private-source")])
    calls=[]
    def invoke(body,on_event=None):
        if body["action"]=="preview":
            return dict(status="ok",system="fixture",definitions=[])
        calls.append(body["prompt"])
        assert body["knowledge"] and not body["writable"]
        assert not any(s in body["prompt"] for s in ("Unused rule body.","Price must be in cents."))
        if len(calls)==1:
            assert "Do not change existing payment routes." in calls[0] and "Test billing" in calls[0]
            assert on_event.read_knowledge({"id":"../secret"}).get("error")
            knowledge.save(root,dict(revision=book["revision"],rules=[]))
            assert on_event.read_knowledge({"id":"billing"})["text"]==rule()["text"]
            return dict(status="ok",text='{"verdict":"confirmed","summary":"confirmed"}',session_id="held.jsonl")
        assert "Do not change existing" not in calls[1] and body["session_id"]=="held.jsonl"
        assert on_event.read_knowledge({"id":"billing"})["text"]==rule()["text"]
        return dict(status="ok",text="Use cents for refunds. [[kb:billing]]",session_id="held.jsonl")
    app.pi.catalog={"test":["main"]}
    monkeypatch.setattr(app.pi,"_invoke",invoke)
    result=app.factory.context(pid,dict(options=template["options"],channel="notification"))
    assert "Test billing" in result["enrich"] and "Price must" not in result["enrich"]
    preview=app.route(["projects",pid,"context"],{},dict(config=cfg,source="enrich",target="enrich",
                        scenario="incoming",step="ocr_agent"),True)
    assert "read_knowledge" in preview["tools"]
    app.factory.notify(pid,"/trace "+run)
    task=app.factory.state(pid)["tasks"][0]["task_id"]
    rid=app.engine.start(task,app.workflow(task))
    state=wait(app,rid)
    assert len(calls)==2
    with closing(app.store.connect()) as db:
        events=str([r[0] for r in db.execute("SELECT payload FROM events WHERE run_id=?",(rid,))])
        assert "private-source" not in events and "Unused rule body." not in events
    path=next(a["path"] for a in state["artifacts"] if a["name"]=="context_pack.md")
    text=(root/path).read_text("utf8")
    assert "src/service.py#amount" in text and "extra" not in text and "payment routes" not in text


@pytest.mark.parametrize("phase",["enrich","architect"])
def test_rules_on_demand_and_exclusions(local,phase):
    app,pid,root=local
    setup(root)
    calls=[]
    def runner(**kw):
        calls.append(kw["prompt"])
        text='{"read_knowledge":"billing"}' if len(calls)==1 else "resolved context"
        return dict(status="ok",text=text)
    app.engine.runner=runner
    cfg=factory_preset("fast")
    for k,v in cfg["phases"].items():
        v["enabled"]=k==phase
        v["gate"]["mode"]="off"
    cfg["phases"]["enrich"]["settings"].update(briefing=False,code_research=True)
    cfg["phases"]["architect"]["settings"]["mermaid"]=False
    cfg["phases"][phase]["settings"]["use_kb"]=True
    task=projects.create_task(app.store,pid,"test")
    wait(app,app.engine.start(task["id"],cfg))
    assert len(calls)==2 and "read_knowledge" in calls[0]
    assert ("Test billing" in calls[0]) == (phase=="enrich")
    assert ("payment routes" in calls[0]) == (phase=="enrich")
    assert "Price must be in cents." not in calls[0] and "Price must be in cents." in calls[1]
    assert "Unused rule body." not in calls[1]
    cfg["phases"][phase]["input_exclusions"]={"executor":["rules"]}
    wait(app,app.engine.start(task["id"],cfg))
    assert "Test billing" not in calls[-1] and "payment routes" not in calls[-1]
    assert "read_knowledge" not in calls[-1]

def test_only_confirmed_sources_are_marked_current(local):
    _,_,root=local
    book=setup(root)
    assert not book["changed"]
    (root/"src/service.py").write_text("def amount(): return 99")
    assert set(knowledge.describe(root)["changed"])=={"billing","scope","extra"}
    with pytest.raises(ValueError,match="изменились"):
        knowledge.save(root,book)
    checked=knowledge.save(root,dict(knowledge.describe(root),verified=["billing"]))
    assert set(checked["changed"])=={"scope","extra"}
    assert set(knowledge.snapshot(root)["changed"])=={"scope","extra"}

def test_architect_uses_handoff_and_lazy_lookups(local,monkeypatch):
    app,pid,root=local
    book=setup(root)
    (root/".wf-composer/kb/other.md").write_text("Legacy rule body.")
    cfg=factory_preset("standard")
    for k,v in cfg["phases"].items():
        v["enabled"]=k in ("enrich","architect")
        v["gate"]["mode"]="off"
        v["model"]="pi/test/main"
    cfg["phases"]["enrich"]["settings"].update(briefing=False,code_research=True,use_kb=True)
    spec=cfg["phases"]["architect"]
    spec["settings"].update(mermaid=False,use_kb=True)
    spec["gate"].update(mode="agent",reviewers=["judge"],model="pi/test/main")
    task=projects.create_task(app.store,pid,"test")
    app.pi.catalog={"test":["main"]}
    calls=[]
    def invoke(body,on_event=None):
        if body["action"]=="preview":
            return dict(status="ok",system="fixture",definitions=[])
        prompt=body["prompt"]
        calls.append(prompt)
        assert not body["writable"] and body["knowledge"]
        if len(calls)==1:
            assert "payment routes" in prompt and "Legacy rule body." in prompt and "Test billing" in prompt
            assert "Требование · Test scope" in prompt and "Рекомендация · Test extra" in prompt
            assert knowledge.POLICY in prompt
            assert on_event.read_knowledge({"id":"billing"})["text"]==rule()["text"]
            return dict(status="ok",text="Use cents for refunds. [[kb:billing]]")
        assert "Use cents for refunds." in prompt and "src/service.py#amount" in prompt
        assert "[kb:billing] (Текущая реализация" in prompt
        assert prompt.count(knowledge.POLICY)==1
        assert all(r["title"] not in prompt and r["text"] not in prompt for r in book["rules"])
        assert "Legacy rule body." not in prompt and "other.md" not in prompt
        if len(calls)==2:
            index=on_event.read_knowledge({"id":"*"})["index"]
            assert all(set(r)=={"id","title","category"} for r in index)
            assert {r["id"]:r["category"] for r in index}==dict(scope="requirement",billing="implementation",
                                                                extra="recommendation",**{"@1":"implementation"})
            assert {r["id"] for r in index}=={"scope","billing","extra","@1"}
            assert on_event.read_knowledge({"id":"scope"})["text"]==book["rules"][0]["text"]
            assert on_event.read_knowledge({"id":"@1"})["text"]=="Legacy rule body."
            return dict(status="ok",text="Only apply the billing change. [[kb:scope]]")
        assert len(calls)==3
        return dict(status="ok",text='{"verdict":"pass","findings":false,"feedback":""}')
    monkeypatch.setattr(app.pi,"_invoke",invoke)
    for gate in (False,True):
        body=dict(config=cfg,source="architect",target="architect",scenario="gate" if gate else "incoming")
        if gate:
            body.update(gate=True,reviewer="judge")
        result=app.route(["projects",pid,"context"],{},body,True)
        assert "read_knowledge" in result["tools"]
        assert not any("payment routes" in p["text"] or "Test billing" in p["text"] for p in result["parts"])
        spec["settings"]["use_kb"]=False
        result=app.route(["projects",pid,"context"],{},body,True)
        assert "read_knowledge" not in result["tools"]
        spec["settings"]["use_kb"]=True
    result=wait(app,app.engine.start(task["id"],cfg))
    assert len(calls)==3
    with closing(app.store.connect()) as db:
        events=str([r[0] for r in db.execute("SELECT payload FROM events WHERE run_id=? AND phase='architect'",(result['run_id'],))])
        assert "База знаний · список правил" in events and "База знаний · scope" in events
        assert "Unused rule body." not in events


def test_architect_cli_catalog_then_rule_without_replaying_context(local):
    app,pid,root=local
    setup(root)
    (root/".wf-composer/context_pack.md").write_text("Selected Enrich findings.")
    cfg=factory_preset("fast")
    for k,v in cfg["phases"].items():
        v["enabled"]=k=="architect"
        v["gate"]["mode"]="off"
    spec=cfg["phases"]["architect"]
    spec["settings"].update(mermaid=False,use_kb=True)
    calls=[]
    def runner(**kw):
        calls.append(kw["prompt"])
        responses=['{"read_knowledge":"*"}','{"read_knowledge":"scope"}',"Design [[kb:scope]]"]
        return dict(status="ok",text=responses[len(calls)-1],session_id="held")
    app.engine.runner=runner
    task=projects.create_task(app.store,pid,"test")
    wait(app,app.engine.start(task["id"],cfg))
    assert "Selected Enrich findings." in calls[0] and "Test scope" not in calls[0]
    assert "Test scope" in calls[1] and "payment routes" not in calls[1]
    assert "payment routes" in calls[2] and "Test billing" not in calls[2]
    assert all("Selected Enrich findings." not in msg for msg in calls[1:])


def test_enrich_selects_rules_without_research(local):
    app,pid,root=local
    setup(root)
    (root/".wf-composer/kb/other.md").write_text("Unused legacy body.")
    calls=[]
    def runner(**kw):
        calls.append(kw["prompt"])
        return dict(status="ok",text="Preserve routes. [[kb:scope]]")
    app.engine.runner=runner
    cfg=factory_preset("fast")
    for k,v in cfg["phases"].items():
        v["enabled"]=k=="enrich"
        v["gate"]["mode"]="off"
    phase=cfg["phases"]["enrich"]
    phase["settings"].update(briefing=False,code_research=False,use_kb=True)
    for excluded in (False,True):
        phase["input_exclusions"]={"executor":["rules"]} if excluded else {}
        task=projects.create_task(app.store,pid,"task text")
        roles=app.route(["tasks",task["id"],"launch-roles"],{},dict(config=cfg),True)
        assert any(row["phase"]=="enrich" and row["kind"]=="executor" for row in roles) == (not excluded)
        result=wait(app,app.engine.start(task["id"],cfg))
        path=next(a["path"] for a in result["artifacts"] if a["name"]=="context_pack.md")
        text=(root/path).read_text("utf8")
        assert "task text" in text and "Unused legacy body." not in text and "Test billing" not in text
        assert ("Preserve routes. [kb:scope]" in text) == (not excluded)
    assert len(calls)==1 and "Unused legacy body." in calls[0]

def test_old_knowledge_defaults_to_observed_behavior(local):
    app,pid,root=local
    old=rule(mode="always")
    del old["category"]
    file=root/".wf-composer/kb/knowledge.json"
    raw=json.dumps({"format":knowledge.LEGACY_FORMAT,"rules":[old]})
    file.write_text(raw,encoding="utf-8")
    book=knowledge.describe(root)
    assert book["rules"][0]["category"]=="implementation"
    assert file.read_text(encoding="utf-8")==raw
    assert "Текущая реализация" in knowledge.instructions(knowledge.snapshot(root))
    with pytest.raises(ValueError):
        knowledge.save(root,dict(revision=book["revision"],rules=[dict(old,category="made_up")]))
    with pytest.raises(ValueError):
        knowledge.save(root,dict(revision=book["revision"],rules=[old]))
    book=knowledge.save(root,book)
    assert json.loads(file.read_bytes())["format"]==knowledge.FORMAT
    assert not book["changed"]
    for category in knowledge.CATEGORIES:
        book=knowledge.save(root,dict(revision=book["revision"],rules=[dict(old,category=category)]))
        assert knowledge.snapshot(root)["rules"][0]["category"]==category


def test_citation_categories_survive_handoff(local):
    from types import SimpleNamespace
    from wf_composer.model_context import assemble,part
    _,_,root=local
    setup(root)
    ctx=SimpleNamespace(workspace=root,phase="enrich",state={},data={})
    assert knowledge.read(ctx,{"id":"extra"})["category"]=="recommendation"
    assert knowledge.read(ctx,{"id":"billing"})["category"]=="implementation"
    text=knowledge.cite(ctx,"See [[kb:scope]], [[kb:billing]] or [[kb:extra]].")
    for item in knowledge.CATEGORIES.values():
        assert item["label"] in text
    source=part("context_pack.md","Enrich",text,artifact="context_pack.md")
    assert assemble([source],{},None).count(knowledge.POLICY)==1
    assert knowledge.POLICY not in assemble([source],{"input_exclusions":{"executor":["context_pack.md"]}},None)
    assert knowledge.POLICY not in assemble([part("Task","Task","No reference")],{},None)


def test_scope_only_protects_actual_requirements(local):
    from types import SimpleNamespace
    from wf_composer.scope_review import resolve_requirements
    _,_,root=local
    rules=[rule("contract","topic","Approved constraint.","requirement"),
           rule("observed","always","Current logic.","implementation"),
           rule("advice","topic","Try this first.","recommendation")]
    knowledge.save(root,dict(knowledge.describe(root),rules=rules))
    files={}
    ctx=SimpleNamespace(workspace=root,task=dict(prompt="Ticket"),phase="enrich",item={"id":"abc"},sid=None,
                        config={"phases":{"enrich":{"settings":{"use_kb":True,"scope_decider":"agent"}}}},
                        data={},state={"results":[]},artifact=files.__setitem__,read=files.__getitem__,checkpoint=lambda *args:None)
    knowledge.read(ctx,{"id":"advice"})
    knowledge.read(ctx,{"id":"contract"})
    lines=[knowledge.cite(ctx,"- "+r["text"]+" [[kb:"+r["id"]+"]]") for r in rules]
    result={"text":"# Task\n"+"\n".join(lines)}
    verdict={"scope":[dict(text=line,reason="unconfirmed",decision="drop") for line in lines]}
    resolve_requirements(ctx,result,verdict)
    assert lines[0] in result["text"] and not any(line in result["text"] for line in lines[1:])
