from types import SimpleNamespace
import json
import sys
import pytest

from test_artifact_revision import case, calls
from wf_composer.attempts import current_outputs
from wf_composer.check_safety import environment, inspect, validate_args
from wf_composer.phase_quality import _run
from wf_composer.revision import section_index, apply_revision
from wf_composer.story_order import ordered
from wf_composer.analytics import AnalyticsService


def test_dependencies():
    tree = [{"stories":[{"id":"S9","depends_on":["S13a"]},{"id":"S13a"},{"id":"S13b","depends_on":["S9"]}]}]
    assert [s["id"] for s in ordered(tree)] == ["S13a","S9","S13b"]
    tree[0]["stories"][1]["depends_on"] = ["S9"]
    with pytest.raises(ValueError,match="Цикл"):
        ordered(tree)
    tree[0]["stories"][1]["depends_on"] = ["S0"]
    with pytest.raises(ValueError,match="S0"):
        ordered(tree)


def test_current_versions_and_patch():
    text = "# A\n"+("x"*17000)+"\n\n## B\nold\n\n## C\nkept"
    ctx = SimpleNamespace(phase="plan", previous={"files":{"plan.md":text}})
    digest, sections = section_index(ctx)
    assert len(sections)==3
    reply={"base":digest,"sections":{"K2":"## B\nnew"}}
    assert apply_revision(ctx,json.dumps(reply))==text.replace("old","new")
    reply["base"]="other"
    with pytest.raises(ValueError, match="Исходный"):
        apply_revision(ctx,json.dumps(reply))
    rows = [dict(phase="plan", result={"text":v}) for v in ("old","new")]
    assert current_outputs({"results":rows})==rows[-1:]


def test_redact_and_no_inherited_key(tmp_path,monkeypatch):
    monkeypatch.setenv("TEST_API_KEY","CONTROL_987")
    assert "TEST_API_KEY" not in environment(tmp_path)
    (tmp_path/"test.txt").write_text("API_KEY=CONTROL_987\nAuthorization: Bearer CONTROL_987\n")
    result=_run(tmp_path,[sys.executable,"-c","print(open('test.txt').read())"])
    assert "CONTROL_987" not in json.dumps(result) and "redacted" in result["output"]
    with pytest.raises(ValueError):
        validate_args(["check","--api-key","CONTROL_987"])


def test_check_preview_does_not_import_modules(case,tmp_path):
    root=tmp_path/"sub"
    root.mkdir()
    (root/"pyproject.toml").write_text('[project]\nname="test"\ndependencies=["pytest<9"]')
    (root/"test_debug.py").write_text("import requests\nrequests.get('invalid')\nraise RuntimeError('not executed')")
    (tmp_path/"run.py").write_text("# sub")
    case.cfg["phases"]["verify"]["settings"].update(checks=["test","coverage"])
    rows=inspect(tmp_path,case.cfg,[],"python run.py")
    assert rows[0]["risks"]==["test_debug.py"] and rows[0]["dependencies"]==1
    assert "run.py" in rows[0]["scripts"]
    assert rows[-1]["argv"]==[]


def test_panel_batches_24_questions_and_saves_ids(case):
    case.enable("enrich")
    cfg=case.cfg["phases"]["enrich"]["settings"]
    cfg.update(depth="edge_cases",respondent="ai_panel",briefing=True,code_research=False)
    qs=[f"Question {i}?" for i in range(24)]
    positions={f"Q{i+1:03}":f"Answer {i}" for i in range(24)}
    results=iter([qs,positions,positions,positions,positions,qs])
    case.engine.runner=lambda **kw:dict(status="ok",text=json.dumps(next(results)))
    rid=case.start()
    s=case.wait(rid,"done")
    assert calls(case,rid).count("synthesis")==1
    assert len(calls(case,rid))==6
    assert any(a["name"]=="questions.json" for a in s["artifacts"])


def test_story_decision_and_retry_evidence_reach_only_the_relevant_build_and_gate(case):
    case.enable("build")
    case.cfg["phases"]["build"]["gate"].update(mode="agent", max_retries=1)
    (case.root / "repo" / ".wf-composer" / "context_pack.md").write_text("Shared context")
    first = []
    def runner(**kwargs):
        if not first and kwargs["writable"]:
            first.append(str(kwargs["prompt"]))
            return dict(status="ok", text='{"status":"blocked","summary":"Missing proof"}')
        return case.run_model(**kwargs)
    case.engine.runner = runner
    stories = [dict(id="A", title="first", description="pilot", requires_approval=True),
               dict(id="B", title="second", description="next")]
    rid = case.start(stories=stories, init_git=True, allow_empty_commit=True)
    decision = case.wait(rid, "waiting", "story_approval")
    case.decide(rid, decision, "accept", {"note": "local pilot only"})
    paused = case.wait(rid, "waiting", "operation_failed")
    with pytest.raises(ValueError, match="4000"):
        case.decide(rid, paused, "retry", {"note": "x"*4001})
    case.decide(rid, paused, "retry", {"note": "pilot snapshot abc123"})
    case.wait(rid, "done")
    assert first[0].count("local pilot only") == 1
    assert "abc123" not in first[0]
    assert len(case.calls) == 6
    for i, call in enumerate(case.calls):
        for text in ("local pilot only", "pilot snapshot abc123"):
            assert call["prompt"].count(text) == int(i in (0, 2))


def test_gate_advice_and_pending_draft(case):
    case.enable("plan")
    phase=case.cfg["phases"]["plan"]
    phase["gate"].update(mode="agent",max_retries=1)
    phase["settings"].update(auto_slice=True,decomposition_mode="auto")
    tree=[{"id":"E1","title":"Epic","description":"Goal","stories":[
        {"id":"S1","title":"one","description":"work","depends_on":["S2"]},
        {"id":"S2","title":"two","description":"first"}]}]
    responses=iter(["old",json.dumps(dict(verdict="reject",feedback="old feedback")),
        "corrected",json.dumps(dict(verdict="pass",feedback="open advice",findings=True)),json.dumps(tree),
        json.dumps(dict(verdict="pass",feedback="ok"))])
    prompts=[]
    def runner(**kw):
        prompts.append(str(kw["prompt"]))
        return dict(status="ok",text=next(responses))
    case.engine.runner=runner
    rid=case.start()
    s=case.wait(rid,"waiting","hierarchy")
    assert "old feedback" not in prompts[-2] and prompts[-2].count("open advice")==1
    assert "S2" in prompts[-1] and "corrected" in prompts[-1]
    d=s["decision"]
    tree[0]["title"]="Updated Epic"
    state=case.engine.save_proposal(rid,dict(decision_id=d["decision_id"],revision=d["revision"],epics=tree))
    assert state["status"]=="waiting" and state["decision"]["details"]["epics"]==tree
    case.decide(rid,state,"accept")
    final=case.wait(rid,"done")
    assert [s["id"] for s in final["stories"]]==["S2","S1"]


def test_usage_snapshot_not_added_to_final(case):
    case.enable("plan")
    rid=case.start()
    case.wait(rid,"done")
    def total():
        return AnalyticsService(case.store).summary(run_id=rid)["total"]
    before=total()
    with case.store.transaction() as con:
        call=con.execute("SELECT call_id FROM calls WHERE run_id=?",(rid,)).fetchone()[0]
        for n in (10,30):
            payload=json.dumps(dict(call_id=call,total={"input_tokens":n,"output_tokens":n}))
            con.execute("""INSERT INTO events(run_id,task_id,phase,kind,payload,created_at)
                VALUES(?,?,'plan','context_usage',?,datetime('now'))""",(rid,case.task["id"],payload))
    assert total()["input_tokens"]==before["input_tokens"]
    with case.store.transaction() as con:
        con.execute("UPDATE calls SET status='failed',input_tokens=NULL,output_tokens=NULL WHERE run_id=?",(rid,))
    assert total()["input_tokens"]==30 and total()["unknown_input_calls"]==1


def test_missing_dependency_waits_without_corrupting_build_budget(case):
    case.enable("build","verify")
    case.cfg["phases"]["verify"]["settings"].update(checks=["test"],post_code=False)
    cmd = {"purpose":"test","language":"python","argv":[sys.executable,"-c",
        "print('ModuleNotFoundError: No module named sample');raise SystemExit(2)"]}
    def runner(**kwargs):
        if "Разберись, почему проверка" in kwargs["prompt"]:
            return dict(status="ok", text=json.dumps(dict(action="report", reason="No declaration")))
        if "Verify · анализ результатов" in kwargs["prompt"]:
            assert "ModuleNotFoundError" in kwargs["prompt"]
            return dict(status="ok", text=json.dumps(dict(route="human", reason="Недостаточно данных окружения")))
        return case.run_model(**kwargs)
    case.engine.runner = runner
    rid=case.start(init_git=True,allow_empty_commit=True,commands=[cmd])
    paused=case.wait(rid,"waiting","quality_intervention")
    assert "окружения" in paused["decision"]["prompt"]
    assert calls(case,rid)==["build","classification","verify_analysis"]
    case.engine.request_control(rid,"stop")


def test_isolated_python_imports_from_worktree(tmp_path,monkeypatch):
    from wf_composer.check_safety import isolated_test,requirements
    import hashlib
    monkeypatch.setenv("PIP_NO_INDEX","1")
    root=tmp_path/"worktree"
    path=root/"sub"/"src"/"example"
    path.mkdir(parents=True)
    (path/"__init__.py").write_text("value='worktree'")
    base=tmp_path/"project"/"example"
    base.mkdir(parents=True)
    (base/"__init__.py").write_text("value='base'")
    monkeypatch.setenv("PYTHONPATH",str(base.parent))
    ctx=SimpleNamespace(workspace=root)
    digest=hashlib.sha256(json.dumps(requirements(root/"sub")[0]).encode()).hexdigest()
    choice=dict(signature="abc123",source=dict(signature=digest,packages=["example"]),ignored=[],runner=None)
    item=dict(cwd="sub",argv=["python","-c","import example; print(example.value)"])
    command,details=isolated_test(ctx,item,choice,_run)
    assert str(root) in details["packages"]["example"][0]
    assert _run(root/"sub",command)["output"].strip()=="worktree"


def test_scope_and_approval_wait_before_mutation(case):
    from pathlib import Path
    case.enable("build","verify")
    case.cfg["phases"]["verify"]["settings"].update(checks=["test"],post_code=False)
    case.enable("enrich")
    case.cfg["phases"]["enrich"]["settings"].update(briefing=False,code_research=False)
    case.cfg["phases"]["enrich"]["gate"]["mode"]="human"
    rid=case.start(init_git=True,allow_empty_commit=True,stories=[{"id":"S1","title":"Review","description":"Example","requires_approval":True}])
    pause=case.wait(rid,"waiting","gate")
    folder=Path(pause["workspace"])
    for name in ("app_one", "app_two"):
        subfolder=folder/name
        subfolder.mkdir()
        (subfolder/"pyproject.toml").write_text('[project]\nname="app"\ndependencies=["pytest"]')
        (subfolder/"test_sample.py").write_text("import pytest\ndef test_ok(): assert True")
        (subfolder/"test_debug.py").write_text("import requests\nrequests.get('invalid')")
    case.decide(rid,pause,"accept")
    p=case.wait(rid,"waiting","check_scope")
    assert p["decision"]["details"]["risks"]==["test_debug.py"]
    assert not case.calls
    case.decide(rid,p,"isolated_checks")
    other=case.wait(rid,"waiting","check_scope")
    assert other["decision"]["details"]["cwd"]!=p["decision"]["details"]["cwd"]
    case.decide(rid,other,"isolated_checks")
    case.wait(rid,"waiting","story_approval")
    assert not case.calls
    case.engine.request_control(rid,"stop")
