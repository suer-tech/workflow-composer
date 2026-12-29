from types import SimpleNamespace
import json
import re
from datetime import datetime
import subprocess
import pytest

from wf_composer import ocr_source, ocr_tools, review_tools
from wf_composer.config import PHASES, factory_preset
from wf_composer.pi_runner import pi_tools
from test_factory import UID


def test_git_evidence_distinguishes_outputs_from_project_edits(tmp_path):
    from wf_composer.engine_context import git_evidence
    subprocess.run(["git","init","-q"],cwd=tmp_path,check=True)
    subprocess.run(["git","-c","user.name=Test","-c","user.email=test@example.com",
                    "commit","--allow-empty","-qm","init"],cwd=tmp_path,check=True)
    output = tmp_path / ".wf-composer" / "runs" / "fixture" / "architecture.md"
    output.parent.mkdir(parents=True)
    output.write_text("phase output")
    assert git_evidence(tmp_path,"base").endswith("dirty=False")
    (tmp_path / "feature.py").write_text("answer = 42")
    assert git_evidence(tmp_path,"base").endswith("dirty=True")


def example(phase="enrich"):
    config = factory_preset("fast")
    for spec in config["phases"].values():
        spec["enabled"] = True
    config["phases"]["verify"]["settings"].update(checks=["lint", "test"])
    config["phases"]["enrich"]["settings"].update(ocr_agent=True, use_kb=True)
    return SimpleNamespace(phase=phase, config=config, task=dict(project_id="p", ocr_run_id=UID),
        engine=SimpleNamespace(store=None), state=dict(ocr_refs=[UID], knowledge=dict(rules=[],legacy=[])),
        data=dict(ocr_limits=dict(refs=[UID],calls=10)))


@pytest.mark.parametrize("phase",PHASES)
def test_reviewer_tools_include_phase_capabilities_and_respect_scope(phase):
    ctx = example(phase)
    access = review_tools.access(ctx, PHASES)
    assert access.ocr
    assert bool(access.checks) == (phase in review_tools.QUALITY)
    tools = pi_tools(False,phase in review_tools.QUALITY,["example.md"],checks=access.checks,
                     scratch=access.scratch,ocr=access.ocr)
    executor = pi_tools(phase in ("test_first","build"),phase in ("build","verify","review","approve"),
                        ["example.md"],checks=("test",) if phase=="build" else (), ocr=phase=="enrich")
    assert set(executor) <= set(tools)
    assert "get_trace" not in pi_tools(False,False,[],disabled=["get_trace"],ocr=access.ocr)
    ctx.task.pop("ocr_run_id")
    assert not review_tools.access(ctx,PHASES).ocr
    assert not review_tools.access(ctx,["review"]).checks


def test_separate_counters_shared_reference_set_and_no_document_storage(monkeypatch):
    ctx = example()
    def read(store,pid,args):
        if args.get("similar"):
            return [dict(id=UID[:-1]+str(i),profile="p") for i in range(10) if not UID.endswith(str(i))]
        return [dict(id=args["ids"][0],profile="p",text="private evidence")]
    monkeypatch.setattr(ocr_source,"_read",read)
    first = ocr_tools.reviewer_reader(ctx,"judge")
    assert len(first("find_similar",{})["runs"])==9
    for _ in range(11):
        assert first("get_document",{"ref":9})["text"]=="private evidence"
    assert ocr_tools.reviewer_reader(ctx,"judge")("get_document",{})["text"]=="private evidence"
    assert ctx.data["ocr_review_calls"]["judge"]==13
    second = ocr_tools.reviewer_reader(ctx,"security",["get_validation"])
    assert "error" in second("get_validation",{})
    assert second("get_document",{"ref":9})["text"]=="private evidence"
    assert len(ctx.state["ocr_refs"])==10 and ctx.data["ocr_limits"]["calls"]==10
    assert "private evidence" not in json.dumps([ctx.state,ctx.data])


def test_trace_fields_together_and_selected(monkeypatch):
    calls=[]
    def read(store,pid,args):
        calls.append(args)
        result = dict(id=UID, profile="p", events=[{"detail":{"fields":{"date":1}}}])
        if "snapshot" in args:
            result["selection"]=dict(fields={"date":1,"sender":"A","token":"hidden"},more_pages=False)
        return [result]
    monkeypatch.setattr(ocr_source,"_read",read)
    reader=ocr_tools.Investigation(None,"p",dict(id=UID,profile="p",fields={"date":1,"sender":"A"}))
    assert reader("get_processing",{})["fields"]=={"date":1,"sender":"A"}
    assert reader("get_trace",dict(snapshot=0))["fields"]=={"date":1,"sender":"A"}
    assert reader("get_trace",dict(field="date"))["events"][0]["detail"]["fields"]=={"date":1}
    for bad in [{"snapshot":False},{"snapshot":-1},{"snapshot":1,"field":"date"},{"field":"../../secret"},{"field":1}]:
        assert "error" in reader("get_trace",bad)
    assert len(calls)==2 and calls[0]["ids"]==[UID] and calls[1]["field"]=="date"


def test_remote_snapshot_paginates_without_losing_null_or_related_fields():
    # Exercise the fixed helper without importing the remote application or accessing a server.
    values={"filed":None,"received":1,"related":"a"*15000,"other":"b"*14000,"secret":"omit"}
    fake = SimpleNamespace(read_private=lambda *args:{"fields":values})
    env=dict(re=re,json=json,trace_store=fake)
    exec(ocr_source._READER[ocr_source._READER.index("def clean"):ocr_source._READER.index("def snapshot(run)")],env)
    row=SimpleNamespace(step_name="fields",payload=dict(artifact="sealed",event_id="x"),pipeline_run_id=UID,
                        created_at=datetime.now())
    pages=[env["snapshot_page"](row,0,n) for n in range(2)]
    assert pages[0]["more_pages"] and not pages[1]["more_pages"]
    assert {**pages[0]["fields"],**pages[1]["fields"]}=={k:v for k,v in values.items() if k!="secret"}
    row.step_name="request"
    assert "error" in env["snapshot_page"](row,0,0)
