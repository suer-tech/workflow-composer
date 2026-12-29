"""Scope decisions and draft reviews run against the real queue, without network."""
import json
from pathlib import Path
import sys

import pytest

from test_artifact_revision import case, calls
from wf_composer.pipeline import Engine
from wf_composer.phase_quality import _verify
from test_pipeline_quality import Context


PASS = {"verdict":"pass", "feedback":"ok"}


def scripted(case, answers):
    turns = iter(answers)

    def run(**kwargs):
        case.calls.append(kwargs)
        value = next(turns)
        if callable(value):
            value = value(Path(kwargs["workspace"]))
        return dict(text=value if isinstance(value,str) else json.dumps(value), status="ok")

    case.engine.runner = run
    return run


@pytest.mark.parametrize("mode", ["agent","human"])
def test_enrich_choices_reach_plan_once_after_resume(case, mode):
    case.enable("enrich","plan")
    phase = case.cfg["phases"]["enrich"]
    phase["settings"].update(briefing=False,code_research=True,scope_decider=mode)
    phase["gate"].update(mode="agent", reviewers=["judge"])
    options = [
        dict(text="- Extra API", decision="drop", reason="No consumer"),
        dict(text="- Check equality", decision="keep", reason="Boundary"),
        dict(text="- Implement the assigned stories.", decision="drop", reason="Bad suggestion"),
    ]
    ctx = "# Scope\n" + "\n".join(x["text"] for x in options)
    runner = scripted(case,[ctx,dict(PASS,scope=options),"Plan"])
    rid = case.start()
    if mode == "human":
        waiting = case.wait(rid,"waiting","scope_choices")
        assert len(waiting["decision"]["details"]["items"]) == 2
        with pytest.raises(ValueError):
            case.decide(rid,waiting,"resolve_scope",{"choices":["keep"]})
        case.engine = Engine(case.store,runner=runner)
        case.decide(rid,waiting,"resolve_scope",{"choices":["keep","drop"]})
    state = case.wait(rid,"done")
    assert calls(case,rid) == ["research","gate","plan"]
    prompt = case.calls[-1]["prompt"]
    assert ("Extra API" in prompt) == (mode=="human")
    assert ("Check equality" in prompt) == (mode=="agent")
    assert "- Implement the assigned stories." in prompt
    art = next(a for a in state["artifacts"] if a["name"]=="scope-decisions.json")
    log = json.loads((Path(state["workspace"])/art["path"]).read_text("utf8"))
    assert log["decider"] == mode and log["items"][0]["resolved"] == ("keep" if mode=="human" else "drop")
    assert len([e for e in case.engine.events(rid) if e["kind"]=="scope_resolved"]) == 1


def test_rejected_graph_stops_before_writing_and_revises_only_graph(case):
    case.enable("test_first")
    phase = case.cfg["phases"]["test_first"]
    phase["settings"]["cfg"] = True
    phase["gate"].update(mode="agent", reviewers=["judge"],max_retries=0)
    def write(root):
        (root/"test_small.py").write_text("def test_ok(): assert True")
        return "One test"
    run = scripted(case,["flowchart TD\nA --> B\nA --> Extra",
        dict(verdict="reject",feedback="Remove unrelated branch"),"flowchart TD\nA --> B",
        dict(PASS,findings=True,feedback="Confirm regression on disk"),write,PASS])
    rid=case.start()
    waiting=case.wait(rid,"waiting","scope_limit")
    assert not any(c["writable"] for c in case.calls)
    case.engine=Engine(case.store,runner=run)
    case.decide(rid,waiting,"extend",{"attempts":1})
    case.wait(rid,"done")
    assert calls(case,rid)==["cfg","scope_graph","cfg","scope_graph","tests","gate"]
    assert "Remove unrelated branch" in case.calls[2]["prompt"]
    assert "Extra" not in case.calls[4]["prompt"]
    assert "безвредных повторов" not in case.calls[4]["prompt"]
    assert "безвредных повторов" in case.calls[3]["prompt"]
    assert "Confirm regression on disk" in case.calls[4]["prompt"]
    assert [i for i,c in enumerate(case.calls) if c["writable"]]==[4]


def test_scope_fix_does_not_regenerate_plan(case):
    case.enable("plan")
    phase = case.cfg["phases"]["plan"]
    phase["settings"].update(auto_slice=True)
    phase["gate"].update(mode="agent",max_retries=1)
    story = dict(id="S1",title="Fix",description="Correct comparison")
    epic = dict(id="E",title="Test",description="Example",stories=[story])
    bad = dict(epic, stories=[story,dict(story,id="S2")])
    scripted(case,["Accepted plan", PASS,[bad],dict(verdict="reject",feedback="S2 duplicates S1"),[epic],dict(PASS,findings=True,feedback="Trim the story")])
    rid=case.start()
    waiting=case.wait(rid,"waiting","hierarchy")
    assert len(waiting["decision"]["details"]["epics"][0]["stories"])==1
    assert "Trim the story" in waiting["decision"]["details"]["feedback"]
    assert "S2 duplicates S1" in case.calls[4]["prompt"]
    case.decide(rid,waiting,"accept")
    case.wait(rid,"done")
    assert calls(case,rid)==["plan","gate","decomposition","scope_hierarchy","decomposition","scope_hierarchy"]


@pytest.mark.parametrize("text",["all tests passed",'{"metrics":{"other":3}}'])
def test_registered_mutation_needs_measurements(tmp_path,text):
    ctx=Context(tmp_path)
    ctx.config["phases"]["verify"]["settings"]["checks"]=["mutation"]
    ctx.register("mutation",f"print({text!r})")
    with pytest.raises(ValueError,match="machine-readable"):
        _verify(ctx)
    assert not ctx.data["quality_checks"]


@pytest.mark.parametrize("mixed", [False, True])
def test_panel_keeps_batches_across_formats(case,mixed):
    case.enable("enrich")
    phase=case.cfg["phases"]["enrich"]
    phase["settings"].update(depth="edge_cases",respondent="ai_panel",code_research=False)
    qs=[f"Question {i}" for i in range(24)]
    pos={f"Q{i+1:03}":f"Answer {i}" for i in range(24)}
    md="\n".join(f"{i+1}. Response {i}" for i in range(24))
    replies=[qs,pos,md,pos,pos,[]] if mixed else [qs,pos,"ambiguous",{},pos,pos,[]]
    scripted(case,replies)
    rid=case.start()
    state=case.wait(rid,"done")
    assert calls(case,rid).count("synthesis")==1
    art=next(a for a in state["artifacts"] if a["name"]=="questions.json")
    items=json.loads((Path(state["workspace"])/art["path"]).read_text("utf8"))
    assert len(items)==24
    assert items[-1]["opinions"]["engineer"]==("Response 23" if mixed else "")
    if not mixed:
        assert all(q["status"]=="open" for q in items)


def test_failed_verify_only_reaches_correction(case,monkeypatch):
    from wf_composer import phase_quality
    case.enable("build","verify","review")
    case.cfg["phases"]["verify"]["settings"].update(checks=["test"],post_code=False)
    case.cfg["phases"]["review"]["settings"].update(
        roles=["correctness","security","test_completeness"],adversarial=True,clean_runs_required=1)
    results=iter([(1,"OLD_MARKER"),(0,"NEW_MARKER")])
    decisions = iter([
        {"route": "build", "reason": "Correct the broken comparator"},
        {"route": "review", "reason": "Comparator now meets the requirement"},
    ])
    def check(cwd,argv,timeout):
        code,msg=next(results)
        return dict(argv=argv,exit_code=code,output=msg,error="")
    def run(**kw):
        if "Verify · анализ результатов" in kw["prompt"]:
            case.calls.append(kw)
            return dict(status="ok", text=json.dumps(next(decisions)))
        if "Challenge these findings" in kw["prompt"]:
            case.calls.append(kw)
            return dict(status="ok", text=json.dumps(dict(PASS, route="approve")))
        return case.run_model(**kw)
    case.engine.runner=run
    monkeypatch.setattr(phase_quality,"_run",check)
    command=dict(purpose="test",language="python",argv=[sys.executable,"-c","pass"])
    rid=case.start(init_git=True,allow_empty_commit=True,commands=[command])
    case.wait(rid,"done",timeout=60)
    issue, = case.engine.state(rid)["findings"]
    assert issue["phase"] == "verify" and issue["reviewer"] == "Verify" and issue["target"] == "build"
    assert issue["text"] == "Correct the broken comparator"
    assert [(h["phase"],h["status"]) for h in issue["history"]]==[
        ("verify","open"),("build","fixed"),("verify","confirmed")]
    stages = calls(case, rid)
    assert stages.count("verify_analysis") == 2 and stages[-4:] == ["review"] * 4
    first, second = [i for i, stage in enumerate(stages) if stage == "verify_analysis"]
    assert "OLD_MARKER" in case.calls[first]["prompt"]
    assert "Correct the broken comparator" in case.calls[first + 1]["prompt"]
    assert "OLD_MARKER" not in case.calls[first + 1]["prompt"]
    assert "OLD_MARKER" not in case.calls[second]["prompt"] and "NEW_MARKER" in case.calls[second]["prompt"]
    for call in case.calls[-4:]:
        assert "OLD_MARKER" not in call["prompt"] and "NEW_MARKER" in call["prompt"]
