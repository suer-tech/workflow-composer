import json
from pathlib import Path

import pytest

import test_pipeline_engine as support
from wf_composer.pi_runner import PiRunner
from wf_composer.pipeline import DecisionConflict
from wf_composer.test_recovery import _additions


@pytest.mark.parametrize("auto", [True, False])
def test_recover_pi_partial_tests(tmp_path, monkeypatch, auto):
    c = support.EngineTests()
    c.setUp()
    try:
        pi = PiRunner(tmp_path)
        pi.catalog = {"openai-codex": ["fixture"]}
        pi.default_model = "pi/openai-codex/fixture"
        c.engine.runner = pi
        c.enable("test_first", "build")
        c.cfg["phases"]["test_first"]["settings"]["cfg"] = True
        c.cfg["phases"]["build"]["gate"]["mode"] = "human"
        calls = []
        first = b"def test_old():\n    assert 1\n"

        def invoke(body, on_event):
            calls.append(body)
            path = Path(body["workspace"]) / "tests/test_values.py"
            if "Mermaid flowchart" in body["prompt"]:
                text = 'flowchart TD\nA["tests/test_values.py::test_old"] --> B["tests/test_values.py::test_new"]'
            elif "Recovery of a partially" in body["prompt"]:
                assert not body["writable"] and not body["session_id"]
                text = json.dumps(["def test_new():\n    assert 3 == 3"])
            elif "Write runnable tests" in body["prompt"]:
                path.parent.mkdir()
                path.write_bytes(first)
                on_event("agent_message", {"text":"Pi · write", "file":"tests/test_values.py"})
                on_event("agent_message", {"text":"Pi · write", "file":"tests/test_values.py","duration":5})
                return dict(status="failed",error="timeout",write_started=True,deadline="idle" if auto else None)
            else:
                return dict(status="failed",error="stop in build")
            return dict(text=text,status="ok",session_id="session.jsonl")

        monkeypatch.setattr(pi, "_invoke", invoke)
        rid = c.start(init_git=True, allow_empty_commit=True)
        if not auto:
            s = c.wait(rid,"waiting","operation_failed")
            assert s["decision"]["actions"] == ["inspect_tests","stop"]
            s = c.decide(rid,s,"inspect_tests")
            assert s["decision"]["details"]["missing"] == [{"path":"tests/test_values.py","name":"test_new"}]
            path = Path(s["workspace"]) / "tests/test_values.py"
            path.write_bytes(first + b"\n# changes\n")
            with pytest.raises(DecisionConflict):
                c.decide(rid,s,"complete_tests")
            path.write_bytes(first)
            c.decide(rid,s,"complete_tests")
        final = c.wait(rid,"waiting","operation_failed")
        assert final["phase"]=="build", final["decision"]
        path = Path(final["workspace"]) / "tests/test_values.py"
        assert path.read_bytes().startswith(first)
        assert path.read_bytes().count(b"def test_new") == 1
        assert len(calls) == 4
    finally:
        c.doCleanups()


@pytest.mark.parametrize("reply", [[],["def test_new(): pass"],["def test_old(): assert True"],
    ["def test_new(): assert 1\nx = 2"]])
def test_bad_recovery_content_rejected(reply):
    with pytest.raises(ValueError):
        _additions(json.dumps(reply), [{"path":"tests/test_values.py","name":"test_new"}])


@pytest.mark.parametrize("complete", [True, False])
@pytest.mark.parametrize("reason", ["timeout","context","length"])
def test_timeout_resumes_partial_build_without_replaying(tmp_path, monkeypatch, complete, reason):
    c = support.EngineTests()
    c.setUp()
    try:
        pi = PiRunner(tmp_path)
        pi.catalog = {"openai-codex": ["fixture"]}
        pi.default_model = "pi/openai-codex/fixture"
        c.engine.runner = pi
        c.enable("build")
        c.cfg["phases"]["build"]["gate"]["mode"] = "off"
        calls = []
        def invoke(body, on_event):
            path = Path(body["workspace"]) / "work.py"
            calls.append(body)
            if len(calls)==1:
                path.write_text("answer=42")
                for elapsed in ((None, 5) if complete else (None,)):
                    on_event("agent_message", {"text":"Pi · write","file":"work.py","duration":elapsed})
                if reason != "timeout":
                    return dict(status="failed",error=reason,diagnostic={"kind":reason},write_started=True,
                                pi={"diagnostics":[{"kind":reason}]})
                return dict(status="failed",error="deadline",deadline="total",write_started=True,
                            pi={"diagnostics":[{"kind":"timeout"}]})
            if len(calls)==2:
                assert body["parameters"]["recovering"] and not body["session_id"]
                assert "Finish only missing" in body["prompt"] and path.read_text()=="answer=42"
                return dict(status="ok",text='{"status":"implemented","summary":"ready"}')
            return dict(status="ok",text='{"core_changed":false,"contract_changed":false}')
        monkeypatch.setattr(pi,"_invoke",invoke)
        rid=c.start(init_git=True,allow_empty_commit=True)
        if not complete:
            paused = c.wait(rid,"waiting","operation_failed")
            assert len(calls)==1 and "retry" not in paused["decision"]["actions"]
            with pytest.raises(ValueError,match="завершения записи"):
                c.decide(rid,paused,"inspect_build")
            return
        c.wait(rid,"done")
        assert len(calls)==3
        event="timeout_resumed" if reason=="timeout" else "context_resumed"
        assert any(e["kind"]==event for e in c.engine.events(rid))
    finally:
        c.doCleanups()


def test_timeout_recovery_is_bounded(tmp_path, monkeypatch):
    c = support.EngineTests()
    c.setUp()
    try:
        pi=PiRunner(tmp_path)
        pi.catalog={"openai-codex":["fixture"]}
        pi.default_model="pi/openai-codex/fixture"
        c.engine.runner=pi
        c.enable("build")
        calls=[]
        def stall(body,on_event):
            calls.append(body)
            return dict(status="failed",error="timeout",deadline="idle")
        monkeypatch.setattr(pi,"_invoke",stall)
        rid=c.start(init_git=True,allow_empty_commit=True)
        s=c.wait(rid,"waiting","operation_failed")
        assert len(calls)==3 and "retry" in s["decision"]["actions"]
    finally:
        c.doCleanups()


def test_pi_activity_extends_idle_deadline_but_not_hard_limit(tmp_path, monkeypatch):
    import shutil
    from wf_composer import pi_runner
    if not shutil.which("node"):
        pytest.skip("Node is required")
    (tmp_path/"node_modules/@earendil-works/pi-coding-agent").mkdir(parents=True)
    (tmp_path/"bridge.mjs").write_text("""
        let body = "";
        for await (const chunk of process.stdin) body += chunk;
        const {mode} = JSON.parse(body);
        const id=setInterval(()=> {
            if (mode!=="idle") console.log(JSON.stringify({activity:true}));
        },150);
        if (mode==="progress") setTimeout(()=>{
            clearInterval(id);console.log(JSON.stringify({status:"ok"}));
        },1300);
    """)
    monkeypatch.setattr(pi_runner,"SDK",tmp_path)
    pi=PiRunner(tmp_path)
    assert pi_runner.pi_limits({})=={"timeout":3600,"idle_timeout":90}
    assert pi_runner.pi_limits({"idle_timeout":600})["idle_timeout"] == 600
    assert pi_runner.pi_limits({"timeout":30})["idle_timeout"] == 30
    for mode in ("progress","idle","total"):
        body=dict(action="run",mode=mode,parameters={"timeout":2 if mode=="total" else 6,"idle_timeout":1})
        result=pi._invoke(body)
        if mode=="progress":
            assert result["status"]=="ok"
        else:
            assert result["deadline"]==mode
