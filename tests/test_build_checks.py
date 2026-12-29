from pathlib import Path
import shutil
import sys
import time
from types import SimpleNamespace

import pytest

from test_artifact_revision import case
from wf_composer import pi_runner
from wf_composer.build_checks import run_check
from wf_composer.config import factory_preset


def test_cli_reviewer_can_draft_and_check_the_original_only(case):
    import json
    case.enable("build","verify")
    case.cfg["phases"]["build"]["gate"].update(mode="agent",reviewers=["judge"])
    case.cfg["phases"]["verify"]["settings"].update(checks=["test"],post_code=False)
    command = [sys.executable,"-c","from pathlib import Path; assert Path('first.txt').read_text()=='applied'"]
    requests = iter([
        {"draft":{"op":"write","name":"first.txt","text":"draft"}},
        {"draft":{"op":"edit","name":"first.txt","old":"draft","new":"changed"}},
        {"draft":{"op":"read","name":"first.txt"}},
        {"run_check":{"purpose":"test"}},
        {"verdict":"pass","feedback":"checked"},
    ])
    review=[]
    def run(**kwargs):
        body=kwargs["prompt"]
        if "Verify · анализ результатов" in body:
            return case.run_model(**kwargs)
        if "Assess this phase output" in body or review:
            assert not kwargs["writable"]
            review.append(str(body))
            return dict(text=json.dumps(next(requests)),status="ok",session_id="judge")
        return case.run_model(**kwargs)
    case.engine.runner=run
    rid=case.start(init_git=True,allow_empty_commit=True,
                   commands=[dict(language="python",purpose="test",argv=command)])
    result=case.wait(rid,"done")
    assert len(review)==5 and "changed" in review[3] and "passed" in review[4]
    assert (Path(result["workspace"])/"first.txt").read_text()=="applied"


def test_build_feedback_and_independent_verify(case, tmp_path, monkeypatch):
    pi = pi_runner.PiRunner(tmp_path)
    pi.catalog = {"openai-codex": ["fixture"]}
    pi.default_model = "pi/openai-codex/fixture"
    case.engine.runner = pi
    case.enable("build", "verify", "review")
    case.cfg["phases"]["review"]["settings"].update(clean_runs_required=1)
    case.cfg["phases"]["verify"]["settings"].update(checks=["test"], post_code=False)
    case.cfg["phases"]["build"]["gate"]["mode"] = "agent"
    log = tmp_path / "count"
    command = [sys.executable, "-c", f"open({str(log)!r},'a').write('x'); print('token' + '=hid' + 'den'); "
               "import pathlib; assert pathlib.Path('first.txt').read_text() == 'applied'"]
    got = []
    def invoke(body, on_event):
        if body["writable"]:
            assert body["checks"] == ("test",)
            got.append(on_event.run_check({"purpose":"test"}))
            assert on_event.project_diff() == ""
            result = case.run_model(**body)
            assert "first.txt" in on_event.project_diff()
            got.append(on_event.run_check({"purpose":"test"}))
            return result
        if "run_check" in body["prompt"]:
            assert body["checks"] == ("test",)
            assert on_event.run_check({"purpose":"test"})["status"] == "passed"
        else:
            assert not hasattr(on_event, "run_check") and not body["checks"]
        return case.run_model(**body)
    monkeypatch.setattr(pi, "_invoke", invoke)
    rid = case.start(init_git=True, allow_empty_commit=True,
                     commands=[dict(language="python",purpose="test",argv=command)])
    case.wait(rid, "done", timeout=60)
    assert [r["status"] for r in got] == ["failed", "passed"]
    reviewers = [c for c in case.calls if c.get("checks") and not c["writable"]]
    assert len(reviewers) >= 2 and reviewers[0]["scratch"]
    assert log.read_text() == "x" * (3+len(reviewers))
    review = case.calls[-1]["prompt"]
    assert "build_evidence" in review and "verified_snapshot" in review
    assert '"status": "failed"' in review and '"status": "passed"' in review
    assert "hidden" not in review
    assert all("hidden" not in r["output"] for r in got)
    events = case.engine.events(rid)
    assert len([e for e in events if e["kind"]=="agent_message" and "check" in e["payload"]]) == 2 + len(reviewers)


def context(root):
    cfg = factory_preset("fast")
    cfg["phases"]["verify"]["enabled"] = True
    cfg["phases"]["verify"]["settings"].update(checks=["test","lint"], language="auto")
    return SimpleNamespace(workspace=root, phase="build", state={"phases":["build","verify"]},
                           config=cfg, commands=[], read=lambda name:"", check_workspace=lambda **kw:None)


def test_scoped_python_checks_and_scope_change(tmp_path, monkeypatch):
    ctx = context(tmp_path)
    test = tmp_path / "tests" / "test_ok.py"
    test.parent.mkdir()
    test.write_text("def test_ok(): assert True\n")
    (test.parent / "test_other.py").write_text("def test_other(): assert False\n")
    args = {"purpose":"test", "files":["tests/test_ok.py"]}
    for bad in (dict(args, argv=["echo"]),dict(args, project=".."),dict(args, purpose="sast"),
                dict(args, files=["../test_ok.py"]),dict(args,files=["-x"]),
                dict(args,files=["tests/../test_ok.py"])):
        assert run_check(ctx, bad)["status"] == "unavailable"
    monkeypatch.setattr("wf_composer.phase_quality._python_tool", lambda *a:sys.executable)
    r = run_check(ctx, args)
    assert r["status"] == "passed", r
    r = run_check(ctx, dict(args, files=["tests/test_ok.py::test_ok"]))
    assert r["status"] == "passed" and "1 passed" in r["output"]
    assert run_check(ctx, dict(args, files=["tests/test_ok.py::test_missing"]))["status"] == "unavailable"
    (test.parent / "test_other.py").write_text("import requests\nrequests.get('http://invalid')\n")
    assert run_check(ctx, args)["status"] == "unavailable"
    ctx.phase = "verify"
    assert run_check(ctx, args)["status"] == "unavailable"


@pytest.mark.skipif(not shutil.which("node"), reason="requires Node")
def test_bridge_accepts_multiple_check_results(monkeypatch, tmp_path):
    (tmp_path/"node_modules/@earendil-works/pi-coding-agent").mkdir(parents=True)
    (tmp_path/"bridge.mjs").write_text("""
import {createInterface} from 'node:readline';
const lines=createInterface({input:process.stdin});
const iter=lines[Symbol.asyncIterator]();
const get=async()=>JSON.parse((await iter.next()).value);
const request=await get();
const out=data=>console.log(JSON.stringify(data));
for (const [i,purpose] of request.checks.entries()) {
  out({tool:"run_check"});
  out({checkId:i+1,check:{purpose}});
  const r=await get();
  out({tool:"run_check",duration:1200});
  if (r.checkId!==i+1 || r.result.purpose!==purpose) process.exit(1);
}
out({status:"ok",text:"success"});
lines.close(); process.stdin.destroy();
""")
    monkeypatch.setattr(pi_runner,"SDK",tmp_path)
    received=[]
    activity=[]
    def on_event(kind, payload):
        activity.append(payload.get("active_tool"))
    def check(args):
        received.append(args["purpose"])
        time.sleep(1.3)  # Deliberately longer than the Pi idle deadline.
        return args
    on_event.run_check = check
    result = pi_runner.PiRunner(tmp_path)._invoke(dict(action="run",writable=True,
        checks=["lint","test"],parameters={"timeout":12,"idle_timeout":1}),on_event)
    assert result["status"]=="ok", result
    assert received == ["lint","test"]
    assert activity == ["run_check",None,"run_check",None]

def test_ruff_selection_and_unapproved_scripts(tmp_path, monkeypatch):
    ctx = context(tmp_path)
    (tmp_path/"app.py").write_text("x = 1")
    calls = []
    def execute(folder, argv, timeout):
        calls.append(argv)
        return dict(exit_code=0, output="ok", error="", truncated=False)
    monkeypatch.setattr("wf_composer.build_checks._run", execute)
    monkeypatch.setattr("wf_composer.phase_quality._python_tool", lambda *a:sys.executable)
    r = run_check(ctx, {"purpose":"lint", "files":["app.py"]})
    assert r["status"] == "passed", r
    assert calls == [[sys.executable, "-m", "ruff", "check", "--no-fix", "--", "app.py"]]
    (tmp_path/"package.json").write_text('{"scripts":{"test":"my_project_test"}}')
    assert run_check(ctx, {"purpose":"test"})["status"]=="unavailable"
    ctx.config["phases"]["verify"]["settings"]["checks"] = ["test"]
    assert run_check(ctx, {"purpose":"lint"})["status"]=="unavailable"
    assert len(calls)==1


def test_project_selection(tmp_path):
    ctx = context(tmp_path)
    for project in ("A","B"):
        (tmp_path/project).mkdir()
        (tmp_path/project/"pytest.ini").write_text("[pytest]")
    result = run_check(ctx, {"purpose":"test"})
    assert result["status"] == "unavailable" and result["projects"] == ["A","B"]

def test_check_env_is_scoped_to_workspace_and_selection(tmp_path, monkeypatch):
    import os
    from wf_composer.check_safety import _check_env
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    root = tmp_path / ("deep" * 25)
    path = _check_env(root, "first")
    assert path == _check_env(root, "first")
    assert path != _check_env(root, "second")
    assert path != _check_env(tmp_path / "other", "first")
    if os.name == "nt":
        assert path.is_relative_to(tmp_path / "WorkflowComposer")
        assert len(str(path)) < len(str(root))
