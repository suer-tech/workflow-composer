"""Regression cases for intake, policy pinning and sequential local delivery."""
from contextlib import closing
from pathlib import Path
from threading import Event
import json
import subprocess
import sys
import time
from uuid import uuid4

import pytest

from test_factory import local, alerts, wait, answer, UID, setup_factory_repository
from wf_composer import git_ops, projects, ocr_source, ocr_proof
from wf_composer.config import factory_preset
from wf_composer.factory import notification_plan


def finished(app,rid):
    for _ in range(900):
        s=app.engine.state(rid)
        if s["status"]!="running":
            return s
        time.sleep(.04)
    pytest.fail("unresolved worker")


def test_closed_batch_accepts_evidence_once_and_records_rejections(local):
    app,pid=local
    opts=alerts(app,pid)["options"]
    f=app.factory
    f.save(pid,dict(options=opts|dict(intake="single")))
    f.control(pid,dict(action="start"))
    first=f.notify(pid,"https://invalid.example/runs/"+UID+"?token=private","a")
    assert first["status"]=="accepted"
    second=f.notify(pid,"/trace "+UID+" missing field","b")
    assert second["status"]=="supplement"
    assert f.notify(pid,"/trace "+UID+" missing field","b")["status"]=="duplicate"
    with pytest.raises(ValueError):
        f.notify(pid,"/trace "+str(uuid4()))
    state=f.state(pid)
    task,=state["tasks"]
    assert state["events"][0]["status"]=="rejected"
    assert len({e["task_id"] for e in state["events"] if e["task_id"]})==1
    assert "private" not in str(state["events"])
    assert "missing field" in projects.get_task(app.store,task["task_id"])["prompt"]
    assert f.board(pid)["runtime"]["accepted"]==1
    def key(url):
        return notification_plan(dict(notifications=True),url)["tasks"][0]["id"]
    assert key("https://a.example")!=key("https://b.example")


def test_active_map_is_atomic_and_restore_freezes_catalog(local,monkeypatch):
    from wf_composer import settings
    app,pid=local
    alerts(app,pid)
    with pytest.raises(ValueError,match="Enrich"):
        app.settings.save_project_workflow(pid,factory_preset("fast"))
    old=app.factory.export(pid)
    app.settings.save_prompt(pid,"review","reviewer:correctness","orphan")
    old["prompts"]["review"]={"reviewer":"common"}
    app.factory.save(pid,old,importing=True)
    assert "reviewer:correctness" not in app.factory.export(pid)["prompts"]["review"]
    app.factory.save(pid,old|{"prompts":{}},importing=True)
    before=app.factory.export(pid)
    version=app.factory.board(pid)["versions"][0]["version"]
    monkeypatch.setitem(settings._CATALOG["phases"]["review"],"executor","changed")
    app.factory.control(pid,dict(action="restore",version=version))
    assert app.factory.export(pid)["prompts"]==before["prompts"]


def test_window_survives_error_and_new_occurrence_has_its_own_case(local,monkeypatch):
    app,pid=local
    f=app.factory
    f.save(pid,dict(options=dict(enabled=True,source="ocr",interval=1)))
    seen=[]
    second=str(uuid4())
    def read(store,key,args):
        seen.append(args)
        return [{"id":UID if len(seen)<3 else second,"finished":"2026-03-01T10:00:00"}]
    monkeypatch.setattr(ocr_source,"connected",lambda *a:True)
    monkeypatch.setattr(ocr_source,"_read",read)
    app.engine.runner=lambda **kw:dict(status="error") if len(seen)==1 else answer("abc",runs=[UID if len(seen)==2 else second])
    f.control(pid,dict(action="start"))
    for _ in range(2):
        f.submit(pid)
        wait(f,pid)
    assert seen[0]["since"]==seen[1]["since"] and seen[0]["since"]
    task,=f.board(pid)["tasks"]
    f.control(pid,dict(action="cancel",task_id=task["id"]))
    f.submit(pid)
    wait(f,pid)
    assert len(f.board(pid)["tasks"])==2 and seen[2]["cursor"][1]==UID
    assert {e["evidence"] for e in f.state(pid)["events"] if e["status"]=="finding"}=={UID,second}


def test_async_admission_does_not_wait_for_git(local,monkeypatch):
    app,pid=local
    other=projects.open_project(app.store,app.store.db_path.parent/"other")["id"]
    f=app.factory
    for target in (pid,other):
        f.save(target,dict(options=dict(notifications=True,mode="launch" if target==pid else "create")))
        f.control(target,dict(action="start"))
    start,release=Event(),Event()
    def blocked(*a,**kw):
        start.set()
        release.wait(5)
        raise ValueError("fixture")
    monkeypatch.setattr(app.engine,"start",blocked)
    f.notify(pid,"first",background=True)
    assert start.wait(2)
    try:
        when=time.monotonic()
        assert f.notify(other,"second")["status"]=="accepted"
        assert time.monotonic()-when<2
    finally:
        release.set()


def test_sequential_factory_uses_previous_commit_and_history(local):
    app,pid=local
    setup_factory_repository(app,pid)
    cfg=factory_preset("fast")
    for name,p in cfg["phases"].items():
        p["enabled"]=name in ("build","approve")
        p["gate"]["mode"]="off"
    cfg["phases"]["approve"]["settings"]["condition"]="always"
    cfg["completion"]["auto_commit"]=True
    app.settings.save_project_workflow(pid,cfg)
    f=app.factory
    f.save(pid,dict(options=dict(notifications=True,mode="launch",sequence=True,branch="main")))
    f.control(pid,dict(action="start"))
    seen=[]
    def runner(**req):
        prompt=req["prompt"]
        if "Implement this story" in prompt:
            path=Path(req["workspace"])/"parser.txt"
            seen.append((path.read_text() if path.exists() else None,prompt))
            path.write_text(str(len(seen)))
            text=json.dumps(dict(status="implemented",summary="normalize field fallback"))
        elif "Classify changes" in prompt:
            text=json.dumps(dict(core_changed=False,contract_changed=False))
        elif "Write one Conventional" in prompt:
            text="fix: adjust parser"
        else:
            raise AssertionError(prompt[:120])
        return dict(text=text,status="ok",session_id=str(uuid4()))
    app.engine.runner=runner
    f.notify(pid,"first alert")
    f.notify(pid,"second alert")
    first,second=f.board(pid)["tasks"]
    assert second["status"]=="queued"
    rid=first["run_id"]
    result=finished(app,rid)
    assert result["decision"]["kind"]=="approve",result.get("decision")
    d=result["decision"]
    app.engine.decide(rid,d["decision_id"],d["revision"],"accept")
    result=finished(app,rid)
    assert result["status"]=="done",result.get("decision")
    f.tick()
    first,second=f.board(pid)["tasks"]
    assert first["commit_sha"] and not first["integrated"]
    assert finished(app,second["run_id"])["decision"]["kind"]=="approve"
    assert seen[1][0]=="1"
    assert first["commit_sha"] in seen[1][1] and "normalize field fallback" in seen[1][1]
    assert not (Path(projects.get_project(app.store,pid)["path"])/"parser.txt").exists()
    assert app.factory.board(pid)["runtime"]["available"]==0


def test_initial_commit_preserves_index_and_ignores_secret_files(local):
    app,pid=local
    project=projects.get_project(app.store,pid)
    root=Path(project["path"])
    git_ops.initialize_repo(root)
    (root/"app.py").write_text("v=1")
    (root/"draft.txt").write_text("private change")
    (root/".env").write_text("private")
    git_ops._git(root,"add","draft.txt")
    old=git_ops._line(root,"rev-parse",":draft.txt")
    assert ".env" in git_ops.initial_files(project)[1]
    with pytest.raises(ValueError):
        git_ops.initial_commit(project,[".env"])
    git_ops.initial_commit(project,["app.py"])
    assert git_ops._line(root,"rev-parse",":draft.txt")==old
    assert git_ops._line(root,"ls-tree","--name-only","HEAD")=="app.py"


def test_failed_dispatch_is_recoverable(local,monkeypatch):
    app,pid=local
    f=app.factory
    app.settings.save_project_workflow(pid,factory_preset("review"))
    f.save(pid,dict(options=dict(notifications=True,mode="launch")))
    f.control(pid,dict(action="start"))
    def boom(rid):
        raise RuntimeError("thread unavailable")
    monkeypatch.setattr(app.engine,"_launch",boom)
    f.notify(pid,"event")
    row,=f.board(pid)["tasks"]
    assert row["status"]=="waiting" and row["decision"]=="interrupted"
    assert row["question"]


def test_report_matches_prepared_tree_and_real_passing_tests(tmp_path):
    pytest.importorskip("coverage")
    from types import SimpleNamespace
    from wf_composer.phase_quality import _run
    root=tmp_path/"project"
    root.mkdir()
    folder=root/"OCR-document-parser"
    (folder/"src").mkdir(parents=True)
    (folder/"tests").mkdir()
    git_ops.initialize_repo(root)
    (folder/"src/parser_fixture.py").write_text("def f(v):\n    return v\n")
    git_ops._git(root,"add",".")
    git_ops._git(root,"commit","-m","fixture")
    (folder/"src/parser_fixture.py").write_text("def f(v):\n    if v:\n        return 2\n    return 0\n")
    (folder/"tests/test_p.py").write_text("from parser_fixture import f\ndef test_f(): assert f(1)==2 and f(0)==0\n")
    git_ops._git(root,"add",".")
    snap=dict(head=git_ops._line(root,"rev-parse","HEAD"),tree=git_ops._line(root,"write-tree"))
    ctx=SimpleNamespace(workspace=root,state=dict(snapshot=snap))
    def run(folder,argv,timeout):
        # The test suite installs coverage into a temporary PYTHONPATH, outside the system interpreter.
        import coverage
        launcher="import sys,runpy;sys.path.insert(0,sys.argv.pop(1));sys.argv.pop(0);runpy.run_path(sys.argv[0],run_name='__main__')"
        return _run(folder,[argv[0],"-c",launcher,str(Path(coverage.__file__).parent.parent),*argv[2:]],timeout)
    result=ocr_proof.execute(ctx,folder,[sys.executable,"-m","pytest","tests"],run,60)
    assert result["exit_code"]==0,result
    proof=result["branch_report"]
    ocr_proof.validate(proof,snap)
    assert len(proof["evidence"])==2
    with pytest.raises(ValueError):
        ocr_proof.validate(proof,dict(snap,tree="other"))


@pytest.mark.parametrize("verdict,complete,automatic",[
    ("no_defect",True,True),("no_defect",False,True),
    ("uncertain",True,False),("uncertain",False,False)])
def test_guarded_diagnosis_keeps_ambiguous_evidence_for_owner(local,monkeypatch,verdict,complete,automatic):
    app,pid=local
    opts=alerts(app,pid,mode="launch")["options"]
    app.factory.save(pid,dict(options=opts|dict(automation="auto")))
    calls=[]
    def runner(**req):
        calls.append(req["prompt"])
        diagnosis=dict(pipeline_run_id=UID,verdict=verdict,
                       summary="Synthetic explanation",evidence=["field is optional","source is empty"])
        return dict(text=json.dumps(diagnosis),status="ok",session_id=str(uuid4()))
    app.engine.runner=runner
    monkeypatch.setattr(ocr_source,"_read",lambda *a:[dict(id=UID,profile="p",text="synthetic",fields={"a":None},
                                                           truncated=not complete)])
    app.factory.notify(pid,"/trace "+UID)
    rid=app.factory.board(pid)["tasks"][0]["run_id"]
    result=finished(app,rid)
    # The agent decides if a source gap affects its diagnosis. Keep the gap visible either way.
    gap = "Текст отсутствует или обрезан"
    if automatic:
        assert result["decision"] is None
    else:
        d=result["decision"]
        assert d["kind"]=="ocr_decision"
        assert (gap in d["details"]["gaps"]) == (not complete)
        app.engine.decide(rid,d["decision_id"],d["revision"],"close_case")
        result=finished(app,rid)
    assert result["status"]=="done" and result["delivery"]["status"]=="no_defect"
    assert not result["delivery"]["commit"] and len(calls)==1
    diagnosis=next(a for a in result["artifacts"] if a["name"]=="diagnosis.md")
    report=(Path(result["workspace"])/diagnosis["path"]).read_text("utf8")
    assert (gap in report) == (not complete)


def test_remember_only_approved_scope_with_unchanged_dependencies(local):
    from types import SimpleNamespace
    from wf_composer.check_safety import preflight
    app,pid=local
    root=Path(projects.get_project(app.store,pid)["path"])
    tests=root/"package"/"tests"
    tests.mkdir(parents=True)
    (tests/"test_a.py").write_text("def test_a(): assert True")
    manifest=root/"package"/"pyproject.toml"
    manifest.write_text('[project]\nname="example"\ndependencies=["pytest>=8"]\n[tool.pytest.ini_options]\ntestpaths=["tests"]\n')
    cfg=factory_preset("fast")
    cfg["phases"]["verify"]["settings"].update(directory="package",language="python",checks=["test"])
    prompts=[]
    def ask(kind,prompt,actions,row):
        assert "trust_isolated" in actions
        prompts.append(prompt)
        return dict(action="trust_isolated")
    def check():
        ctx=SimpleNamespace(config=cfg,task=dict(project_id=pid),engine=app.engine,workspace=root,phase="verify",
            commands=[],ask=ask,read=lambda _: "",checkpoint=lambda *a:None,
            state=dict(phases=["verify"],factory=dict(trust_checks=True)))
        preflight(ctx)
    check()
    check()
    assert len(prompts)==1
    manifest.write_text(manifest.read_text().replace("pytest>=8","pytest>=8.1"))
    check()
    assert len(prompts)==2


def test_monitor_thread_start_failure_does_not_leave_working(local,monkeypatch):
    from wf_composer import factory
    app,pid=local
    f=app.factory
    f.save(pid,dict(options=dict(enabled=True)))
    f.control(pid,dict(action="start"))
    class Broken:
        def __init__(self,**kw):
            pass
        def start(self):
            raise RuntimeError("thread unavailable")
    monkeypatch.setattr(factory,"Thread",Broken)
    with pytest.raises(ValueError):
        f.submit(pid)
    assert pid not in f.workers
    assert f.phase(pid)["status"]=="error" and f.state(pid)["next_at"]


def test_profile_change_is_previewed_without_writing_roles(local):
    app,pid=local
    app.settings.save_prompt(pid,"review","reviewer:correctness","original")
    f=app.factory
    f.save(pid,dict(options=dict(notifications=True)))
    template=f.export(pid)
    incoming=template|dict(prompts={"review":{"reviewer":"common"}})
    changed=f.preview_import(pid,incoming)
    assert any(r["before"]=="original" and r["after"]=="common" for r in changed)
    assert not any(r["before"]=="original" for r in f.preview_import(pid,incoming|dict(import_mode="merge")))
    assert f.export(pid)==template
