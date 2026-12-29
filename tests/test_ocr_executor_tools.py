"""Offline tests for the one trace capability offered to writing agents."""
from contextlib import closing
import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest

from test_factory import UID, alerts, local, setup_factory_repository
from test_factory_reliability import finished
from test_factory_route import proposal
from test_ocr_gate import PASS, decide, diagnosis
from wf_composer import ocr_source, ocr_tools, pi_runner, review_tools
from wf_composer.config import factory_preset


@pytest.mark.parametrize("phase", ["test_first", "build"])
def test_executor_needs_scoped_ocr_and_read_permissions(phase):
    cfg = factory_preset("fast")
    cfg["phases"]["enrich"]["settings"]["ocr_agent"] = True
    active = ["enrich", phase]
    ctx = SimpleNamespace(phase=phase, config=cfg, task={"ocr_run_id": UID}, data={}, state={})
    assert not review_tools.executor_trace(ctx, active)
    ctx.state["ocr_refs"] = ["foreign"]
    assert not review_tools.executor_trace(ctx, active)
    ctx.state["ocr_refs"] = [UID]
    assert review_tools.executor_trace(ctx, active)
    assert not review_tools.executor_trace(ctx, [phase])
    assert "get_model_calls" in pi_runner.pi_tools(True, False, [], ocr=True)
    for muted in [["read"], ["get_document"], ["get_trace"], ["get_processing"], ["get_model_calls"], list(ocr_tools.NAMES)]:
        assert "get_model_calls" not in pi_runner.pi_tools(True, False, [], muted, ocr=True)
        for key in active:
            cfg["phases"][key]["model_options"] = {"executor": {"disabled_tools": muted}}
            assert not review_tools.executor_trace(ctx, active)
            cfg["phases"][key]["model_options"] = {}
    ctx.task.clear()
    assert not review_tools.executor_trace(ctx, active)


@pytest.mark.parametrize(("pi", "timeout"), [(False, False), (True, False), (True, True)])
def test_factory_writers_read_pair_without_recording_its_body(local, monkeypatch, pi, timeout):
    app, pid = local
    setup_factory_repository(app, pid)
    alerts(app, pid)
    profile = app.factory.export(pid)
    profile["options"].update(mode="launch", ocr_proof=False, automation="auto", sequence=False)
    profile["config"]["completion"]["auto_commit"] = False
    phases = profile["config"]["phases"]
    phases["enrich"]["settings"].update(route_decider="human", ocr_model=None)
    phases["enrich"]["gate"]["mode"] = "agent"
    for phase in ("enrich", "test_first", "build"):
        phases[phase].update(model="pi/test/writer" if pi else None, enabled=True)
        phases[phase]["gate"]["model"] = "pi/test/writer" if pi else None
    phases["test_first"]["settings"]["cfg"] = False
    phases["test_first"]["gate"]["mode"] = phases["build"]["gate"]["mode"] = "off"
    app.factory.save(pid, profile, importing=True)
    app.factory.control(pid, {"action":"start"})
    secret = "sample-private-trace-marker"
    def read(store, project, args):
        assert project == pid and args["ids"] == [UID]
        row = dict(id=UID, profile="rtk2", text="sample")
        if args.get("model_calls"):
            assert args["call"] == 3
            row["selection"] = dict(call=3, request=dict(input=secret), response=dict(answer="example"))
        return [row]
    monkeypatch.setattr(ocr_source, "_read", read)
    initial = iter([diagnosis("confirmed"), PASS, proposal("local"), dict(PASS, route="local")])
    writers = []

    def respond(body, on_event=None):
        prompt = body["prompt"]
        if not body["writable"]:
            if "Classify changes" in prompt:
                assert not body.get("ocrTools")
                answer = dict(core_changed=False, contract_changed=False)
            else:
                answer = next(initial)
        else:
            assert "get_model_calls" in prompt
            args = dict(call=3, view="full")
            if pi:
                assert [v["name"] for v in body["ocrTools"]] == ["get_model_calls"]
                assert "error" in on_event.ocr("get_document", {})
                assert "error" in on_event.ocr("get_model_calls", {"ref":1})
                assert on_event.ocr("get_model_calls",args)["request"]["input"] == secret
            elif secret not in prompt:
                assert '"ocr_tool"' in prompt
                return dict(status="ok", text=json.dumps(dict(ocr_tool="get_model_calls", args=args)))
            root = Path(body["workspace"])
            if "Write runnable tests" in prompt:
                (root/"test_example.py").write_text("def test_example(): assert 1 + 1 == 2\n")
                writers.append("test_first")
                answer = "Covered example"
            else:
                if timeout and "build" not in writers:
                    writers.append("build")
                    on_event("agent_message", {"text":"Pi · write", "file":"example.py"})
                    (root/"example.py").write_text("answer = 2\n")
                    on_event("agent_message", {"text":"Pi · write", "file":"example.py", "duration":5})
                    return dict(status="failed", error="timeout", deadline="idle", write_started=True,
                                pi=dict(diagnostics=[dict(kind="timeout", details=secret)]))
                if timeout:
                    assert body["parameters"]["recovering"] and (root/"example.py").is_file()
                else:
                    (root/"example.py").write_text("answer = 2\n")
                writers.append("build")
                answer = dict(status="implemented", summary="Covered example")
        return dict(status="ok", text=answer if isinstance(answer, str) else json.dumps(answer),
                    pi=dict(blocks=[secret]) if pi and body["writable"] else None)

    if pi:
        app.pi.catalog = {"test": ["writer"]}
        monkeypatch.setattr(app.pi, "_invoke", respond)
    else:
        app.engine.runner = lambda **kwargs: respond(kwargs)
    app.factory.notify(pid, "/trace " + UID)
    rid = app.factory.board(pid)["tasks"][0]["run_id"]
    state = finished(app, rid)
    assert state["decision"]["kind"] == "factory_route"
    state = decide(app, rid, state, "develop")
    assert state["status"] == "done", state.get("decision")
    assert writers == ["test_first", "build"] + (["build"] if timeout else [])
    with closing(app.store.connect()) as db:
        logs = [row[0] for row in db.execute("SELECT payload FROM events WHERE run_id=?", (rid,))]
    assert all(secret not in entry for entry in logs)
    if not pi:
        assert sum('"ocr_read"' in entry for entry in logs) == 2
    if timeout:
        assert any(json.loads(entry).get("request", {}).get("pi", {}).get("diagnostics")
                   == [{"kind":"timeout", "deadline":"idle"}] for entry in logs)


def test_writable_pi_bridge_only_exposes_model_calls(tmp_path, monkeypatch):
    """Run the actual Node tool definitions with a local, model-free bridge."""
    if not shutil.which("node") or not (pi_runner.SDK / "node_modules/@earendil-works/pi-coding-agent").is_dir():
        pytest.skip("Pi SDK unavailable")
    tools = (pi_runner.SDK / "tools.mjs").resolve().as_uri()
    (tmp_path / "node_modules/@earendil-works/pi-coding-agent").mkdir(parents=True)
    (tmp_path / "bridge.mjs").write_text("""
        import {createInterface} from "node:readline";
        import {projectTools} from "TOOLS";
        const lines=createInterface({input:process.stdin})[Symbol.asyncIterator]();
        const read=async()=>JSON.parse((await lines.next()).value);
        const r=await read();
        const invoke=async(name,args)=>{
          console.log(JSON.stringify({checkId:1,operation:'ocr',check:{name,args}}));
          return (await read()).result;
        };
        const tools=projectTools(r.workspace,r.writable,null,process.argv[2],{},false,[],null,r.ocrTools,invoke);
        if(!r.writable || r.ocrTools.length!==1 || !tools.some(t=>t.name==='write')) process.exit(1);
        const reply=await tools.find(t=>t.name==='get_model_calls').execute('one',{call:3});
        if(JSON.parse(reply.content[0].text).call!==3) process.exit(2);
        console.log(JSON.stringify({tool:'get_model_calls',duration:10}));
        console.log(JSON.stringify({status:'ok',text:'checked'}));
        process.exit(0);
    """.replace("TOOLS", tools), encoding="utf8")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(pi_runner, "SDK", tmp_path)
    runner = pi_runner.PiRunner(tmp_path)
    runner.catalog = {"test":["writer"]}
    events = []
    def on_event(kind, body):
        events.append(body)
    def reader(name, args):
        assert name == "get_model_calls" and args == {"call":3}
        reader.last_read = dict(call=3, server_reads=1)
        return dict(call=3, response="private-answer")
    on_event.ocr = reader
    result = runner(workspace=tmp_path, prompt="offline", model="pi/test/writer", writable=True, on_event=on_event)
    assert result["status"] == "ok", result
    assert any(e.get("ocr_read") == reader.last_read for e in events)
    assert "private-answer" not in str(events)
