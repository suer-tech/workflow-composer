"""Rejections edit an existing result. Independent checks and new stories stay independent."""
from pathlib import Path
import sys
import threading

import pytest

import test_pipeline_engine as support
from wf_composer.pipeline import Engine
from wf_composer.model_context import recorded_request


@pytest.fixture
def case():
    c = support.EngineTests()
    c.setUp()
    try:
        yield c
    finally:
        c.doCleanups()


def calls(c, rid):
    return [e["call"]["stage"] for e in c.engine.events(rid) if e["kind"]=="call_started"]


@pytest.mark.parametrize("policy", [None, {"questions":8, "rounds":2, "tokens":1, "seconds":1}])
def test_enrich_usage_does_not_suspend_before_review(case, policy):
    case.enable("enrich")
    spec=case.cfg["phases"]["enrich"]
    spec["settings"].update(briefing=False,code_research=True,enrichment="human_edit")
    spec["gate"].update(mode="agent",reviewers=["judge"])
    outputs=iter(["Research", '{"verdict":"pass","feedback":"checked"}'])
    case.engine.runner=lambda **kwargs:dict(status="ok",text=next(outputs),
        input_tokens=700000,cached_input_tokens=650000,output_tokens=42)
    rid=case.start(brief_policy=policy)
    waiting=case.wait(rid,"waiting","context_edit")
    assert calls(case,rid)==["research","gate"]
    progress=waiting["brief_progress"]
    assert "seconds" not in progress and "tokens" not in progress
    assert progress["questions"]==(8 if policy else 24)
    case.decide(rid,waiting,"accept")
    case.wait(rid,"done")


def test_rejected_enrich_uses_approved_context_and_saved_brief_after_restart(case):
    c = case
    c.enable("enrich")
    phase=c.cfg["phases"]["enrich"]
    phase["settings"].update(briefing=True,respondent="ai_panel",depth="short",
                             code_research=True,enrichment="human_edit")
    phase["gate"].update(mode="agent",max_retries=1)
    responses=iter(['["Q1"]',"PM","Engineer","QA","First consensus","Draft",'{"verdict":"pass"}',
                    '{"verdict":"reject","feedback":"Add retry rules"}',"Updated context",'{"verdict":"pass"}'])
    prompts=[]
    def runner(**kwargs):
        prompts.append(str(kwargs["prompt"]))
        return dict(status="ok",text=next(responses))
    c.engine.runner=runner
    rid=c.start()
    first=c.wait(rid,"waiting","context_edit")
    assert calls(c,rid)[-1]=="gate" and "Draft" in prompts[-1]
    c.decide(rid,first,"edit",{"text":"Owner approved version"})
    current=c.wait(rid,"waiting","context_edit")
    assert current["decision"]["details"]["text"]=="Updated context"
    assert calls(c,rid)[-2:]==["revision","gate"] and "Updated context" in prompts[-1]
    assert current["revision_target"]=="context_pack.md"
    c.engine=Engine(c.store,runner=runner)
    c.decide(rid,current,"accept")
    final=c.wait(rid,"done")
    assert calls(c,rid)==["briefing","panel_product_owner","panel_engineer","panel_tester",
                          "synthesis","research","gate","gate","revision","gate"]
    for fragment in ("Owner approved version","First consensus","Add retry rules"):
        assert prompts[8].count(fragment)==1
    events = [e for e in c.engine.events(rid) if e["kind"] == "call_started"]
    revision = recorded_request(c.store, rid, "enrich", events[8]["payload"]["call_id"])["request"]
    assert revision["revision_of"] == next(e["payload"]["attempt_id"] for e in c.engine.events(rid)
                                           if e["kind"] == "phase_started")
    assert prompts[8].count(c.task["prompt"]) == 1
    assert "Interview the task owner" not in prompts[8]
    assert "Updated context" in prompts[9] and "Owner approved version" not in prompts[9]
    root=Path(final["workspace"])/".wf-composer"/"runs"/rid
    assert len(list(root.rglob("brief.md")))==1
    assert {p.read_text("utf8") for p in root.rglob("context_pack.md")}=={"Owner approved version","Updated context"}


@pytest.mark.parametrize("phase",["plan","architect"])
def test_extension_uses_latest_rejected_document(case,phase):
    c=case
    c.enable(phase)
    cfg=c.cfg["phases"][phase]
    if phase=="architect":
        cfg["settings"]["mermaid"]=False
    cfg["gate"].update(mode="human",max_retries=1)
    rid=c.start()
    first=c.wait(rid,"waiting","gate")
    c.decide(rid,first,"reject",{"feedback":"First change"})
    second=c.wait(rid,"waiting","gate")
    c.decide(rid,second,"reject",{"feedback":"Second change"})
    limit=c.wait(rid,"waiting","attempt_limit")
    c.decide(rid,limit,"extend",{"attempts":1})
    third=c.wait(rid,"waiting","gate")
    assert "Plan revision 1" in c.calls[1]["prompt"]
    assert c.calls[2]["prompt"].count("Plan revision 2")==1
    assert "Plan revision 1" not in c.calls[2]["prompt"]
    assert "Second change" in c.calls[2]["prompt"]
    c.decide(rid,third,"accept")
    c.wait(rid,"done")


def test_test_first_corrects_existing_tests_without_regenerating_cfg(case):
    c=case
    c.enable("test_first")
    phase=c.cfg["phases"]["test_first"]
    phase["settings"]["cfg"]=True
    phase["gate"].update(mode="human",max_retries=1)
    requests=[]
    def runner(**kwargs):
        requests.append(kwargs)
        if not kwargs['writable']:
            return dict(status="ok",text="flowchart TD\nA --> B")
        Path(kwargs["workspace"],"test_file.py").write_text(f"def test_total(): assert {len(requests)}")
        return dict(status="ok",text=f"Design version {len(requests)}")
    c.engine.runner=runner
    rid=c.start()
    first=c.wait(rid,"waiting","gate")
    assert "Design version 2" in first["decision"]["details"]["result"]["text"]
    c.decide(rid,first,"reject",{"feedback":"Add a case"})
    second=c.wait(rid,"waiting","gate")
    assert calls(c,rid)==["cfg","tests","revision"]
    assert "Design version 2" in requests[-1]["prompt"] and requests[-1]["prompt"].count("A --> B")==1
    c.decide(rid,second,"accept")
    c.wait(rid,"done")


def test_verify_revises_analysis_without_repeating_successful_command(case):
    c=case
    c.enable("build","verify")
    cfg=c.cfg["phases"]["verify"]
    cfg["settings"].update(checks=["test"],post_code=False)
    cfg["gate"].update(mode="human",max_retries=1)
    counter=c.root/"checked"
    cmd={"purpose":"test","language":"python","argv":[sys.executable,"-c",
         f"open({str(counter)!r},'a').write('x');print('original evidence')"]}
    rid=c.start(init_git=True,allow_empty_commit=True,commands=[cmd])
    first=c.wait(rid,"waiting","gate")
    c.decide(rid,first,"reject",{"feedback":"Explain the evidence"})
    second=c.wait(rid,"waiting","gate")
    a,b=[s["decision"]["details"]["result"] for s in (first,second)]
    assert a["checks"]==b["checks"] and b["analysis"]
    assert counter.read_text()=="x"
    assert "original evidence" in c.calls[-1]["prompt"] and not c.calls[-1]["writable"]
    c.decide(rid,second,"accept")
    c.wait(rid,"done")


def test_review_revises_consolidated_verdict_only(case):
    c=case
    c.enable("review")
    cfg=c.cfg["phases"]["review"]
    cfg["settings"].update(roles=["correctness","architecture_compliance"],clean_runs_required=1)
    cfg["gate"].update(mode="agent",max_retries=1)
    c.gates=[{"verdict":"reject","feedback":"Explain risk"},{"verdict":"pass"}]
    rid=c.start()
    c.wait(rid,"done")
    assert calls(c,rid)==["review","review","gate","revision","gate"]
    assert "Explain risk" in c.calls[3]["prompt"] and "review.json" in c.calls[3]["prompt"]
    assert "architecture_compliance" in c.calls[3]["prompt"]
    assert all(not call["writable"] for call in c.calls)


def test_control_between_calls_preserves_completed_work(case):
    c=case
    c.enable("enrich")
    cfg=c.cfg["phases"]["enrich"]
    cfg["settings"].update(briefing=True,respondent="ai_panel",depth="short",code_research=False)
    hold=threading.Event()
    entered=threading.Event()
    def runner(**kwargs):
        if "Interview the task owner" in kwargs["prompt"]:
            entered.set()
            assert hold.wait(15)
            return dict(status="ok",text='["Question"]')
        return dict(status="ok",text="response")
    c.engine.runner=runner
    rid=c.start()
    try:
        assert entered.wait(10)
        c.engine.request_control(rid,"pause")
    finally:
        hold.set()
    pause=c.wait(rid,"waiting","manual_pause")
    assert calls(c,rid)==["briefing"]
    c.decide(rid,pause,"resume")
    c.wait(rid,"done")
    assert calls(c,rid).count("briefing")==1

def test_build_revision_uses_implementation_and_changes_of_same_story(case):
    c = case
    c.enable("build")
    c.cfg["phases"]["build"]["gate"].update(mode="agent", max_retries=1)
    c.gates = [{"verdict":"reject", "feedback":"Handle missing items"}, {"verdict":"pass"}]
    rid = c.start(init_git=True, allow_empty_commit=True)
    c.wait(rid, "done")
    assert calls(c, rid) == ["build", "classification", "gate", "revision", "classification", "gate"]
    assert "Updated first.txt" in c.calls[2]["prompt"]
    revision = c.calls[3]
    assert revision["writable"]
    for fragment in ("Updated first.txt", "changes.json", "Handle missing items"):
        assert revision["prompt"].count(fragment) == 1


def test_defect_patches_build_reuses_tests_and_measures_new_code(case):
    c = case
    c.enable("build", "verify", "review")
    c.cfg["phases"]["verify"]["settings"].update(checks=["test"], post_code=True)
    c.cfg["phases"]["review"]["settings"].update(roles=["correctness"], clean_runs_required=1)
    counter = c.root / "count"
    command = {"purpose":"test", "language":"python", "argv":[sys.executable, "-c",
        f"open({str(counter)!r},'a').write('x')"]}
    def runner(**kwargs):
        if "Write runnable tests" in kwargs["prompt"]:
            Path(kwargs["workspace"],"test_file.py").write_text("def test_ok(): assert True")
            return dict(status="ok", text="Tests added")
        if "Review · анализ заключений" in kwargs["prompt"]:
            assert "Missing guard" in kwargs["prompt"]
            return dict(status="ok", text='{"route":"build","reason":"Missing guard"}')
        if "Review the current story changes" in kwargs["prompt"] and counter.read_text() == "x":
            return dict(status="ok", text='{"verdict":"reject","feedback":"Missing guard"}')
        return c.run_model(**kwargs)
    c.engine.runner = runner
    rid = c.start(init_git=True, allow_empty_commit=True, commands=[command])
    c.wait(rid, "done")
    issue, = c.engine.state(rid)["findings"]
    assert issue["phase"] == "review" and issue["reviewer"] == "correctness"
    assert [(h["phase"],h["status"]) for h in issue["history"]] == [
        ("review","open"),("build","fixed"),("review","confirmed")]
    assert counter.read_text() == "xx"
    assert calls(c, rid).count("tests") == 1
    assert calls(c, rid).count("review") == 2
    assert any("Missing guard" in call["prompt"] and "Updated first.txt" in call["prompt"]
               for call in c.calls if call["writable"])
