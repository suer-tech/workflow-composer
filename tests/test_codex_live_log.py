"""Run a controlled JSONL process with real pipes and inspect its durable public log."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import partial
import json
import subprocess
import sys
import time

from wf_composer import codex, projects
from wf_composer.config import factory_preset
from wf_composer.engine_context import RunContext
from wf_composer.engine_storage import dump, now
from wf_composer.pipeline import Engine
from wf_composer.store import Store


def use_cli(monkeypatch, root, script):
    cli = root / "fixture_cli.py"
    cli.write_text(script, encoding="utf-8")
    popen = subprocess.Popen

    def start(args, **kwargs):
        if args[0] == "test-codex":
            args = [sys.executable, "-u", str(cli)]
        return popen(args, **kwargs)

    monkeypatch.setattr(codex, "_windows_sandbox_options", lambda *args: [])
    monkeypatch.setattr(codex.subprocess, "Popen", start)


def test_live_commands_are_visible_before_turn_completion_and_only_public_fields_persist(tmp_path, monkeypatch):
    use_cli(monkeypatch, tmp_path, """
import json, sys, time
from pathlib import Path
assert sys.stdin.buffer.read().decode() == "fixture prompt"
def emit(kind, item): print(json.dumps({"type":kind,"item":item}), flush=True)
emit("item.completed", {"type":"reasoning","text":"PRIVATE-THOUGHT"})
emit("item.completed", {"type":"mcp_tool_call","arguments":"INTERNAL-TOOL"})
emit("item.completed", {"type":"agent_message","text":'{"browser_use":{"selector":"INTERNAL-PARAMETERS"}}'})
emit("item.completed", {"type":"agent_message","text":"Проверяю сборку"})
command = {"type":"command_execution","id":"cmd-1","command":"pytest -q","args":"INTERNAL-ARGS"}
emit("item.started", command)
while not Path("continue").exists(): time.sleep(.02)
emit("item.completed", dict(command,aggregated_output="start\\n" + "x"*30000 + "\\nend",exit_code=2))
emit("item.completed", {"type":"agent_message","text":"Готово"})
print(json.dumps({"type":"turn.completed","usage":{"input_tokens":5,"output_tokens":3}}))
""")
    store = Store(tmp_path / "db")
    engine = Engine(store, runner=partial(codex.run_codex, cli_path="test-codex", timeout=10))
    project = projects.open_project(store, tmp_path / "repo")
    task = projects.create_task(store, project["id"], "Проверить сборку")
    state = {"task": task, "stories": [{"id": "S1"}], "project_root": project["path"],
             "queue": [{"id": "attempt", "story_id": "S1", "phase": "build"}],
             "commands": {}, "sessions": {}, "status": "running"}
    with store.transaction() as con:
        con.execute("""INSERT INTO runs(run_id,task_id,project_id,workspace,status,revision,config_json,
                    state_json,created_at,updated_at) VALUES('run',?,?,?,'running',0,?,?,?,?)""",
                    (task["id"], project["id"], project["path"], dump(factory_preset("standard")), dump(state), now(), now()))
        row = con.execute("SELECT * FROM runs WHERE run_id='run'").fetchone()
    ctx = RunContext(engine, row, state)
    with ThreadPoolExecutor(max_workers=1) as worker:
        turn = worker.submit(ctx.dispatch, "fixture prompt", "executor", "sample", False, None)
        try:
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                if any(e["kind"] == "command_started" for e in engine.events("run")):
                    break
                time.sleep(.02)
            before = engine.events("run")
            assert [e["kind"] for e in before] == ["call_started", "agent_message", "command_started"]
            assert not turn.done()
        finally:
            (tmp_path / "repo" / "continue").touch()
        assert turn.result() == "Готово"
    events = engine.events("run")
    assert [e["kind"] for e in events] == [
        "call_started", "agent_message", "command_started", "command_finished", "agent_message", "call_completed",
    ]
    call_id = events[0]["payload"]["call_id"]
    assert all(e["task_id"] == task["id"] and e["story_id"] == "S1" and e["phase"] == "build" and
               e["payload"]["call_id"] == call_id for e in events)
    output = events[3]["payload"]["output"]
    assert output.startswith("start\n") and output.endswith("\nend") and len(output) < 16500
    assert events[3]["payload"]["exit_code"] == 2
    assert events[1]["payload"]["text"] == "Проверяю сборку"
    raw = json.dumps(events, ensure_ascii=False)
    assert "INTERNAL" not in raw and "PRIVATE" not in raw and "fixture prompt" not in raw
    with closing(store.connect()) as con:
        assert tuple(con.execute("SELECT status,input_tokens,output_tokens FROM calls").fetchone()) == ("ok", 5, 3)


def test_streaming_deadline_kills_silent_cli(tmp_path, monkeypatch):
    use_cli(monkeypatch, tmp_path, """
import time
print('{"type":"item.completed","item":{"type":"agent_message","text":"begin"}}', flush=True)
time.sleep(30)
""")
    events = []
    start = time.monotonic()
    result = codex.run_codex(workspace=tmp_path, cli_path="test-codex", prompt="x",
                             timeout=1, on_event=lambda kind, data: events.append((kind, data)))
    assert time.monotonic() - start < 10
    assert result["status"] == "failed" and "timed out" in result["error"]
    assert events == [("agent_message", {"text": "begin"})]
