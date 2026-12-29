"""Exercise whole-document reuse with isolated CLI and Pi session journals."""
import json
from uuid import uuid4

import pytest

import test_artifact_revision as support
from wf_composer import session_documents as docs
from wf_composer.model_context import Prompt, part, recorded_request
from wf_composer.pi_runner import PiRunner

case = support.case


def journal(home, workspace, sid, message, pi):
    root = home / "sessions"
    if pi:
        path = root / sid
        header = dict(type="session", version=3, id=sid.split("_")[1][:-6], cwd=str(workspace))
        record = dict(type="message", parentId=None, id="a",
                      message=dict(role="user", content=[dict(type="text", text=message)]))
    else:
        path = root / "2026/12/16" / f"rollout-local-{sid}.jsonl"
        header = dict(type="session_meta", payload=dict(source="exec", id=sid, cwd=str(workspace)))
        record = dict(type="response_item", payload=dict(type="message", role="user",
                      content=[dict(type="input_text", text=message)]))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(header)+"\n"+json.dumps(record)+"\n", encoding="utf-8")
    return path


def message(plan):
    return Prompt([part("Задача", "Task", "Original task"),
                   part("plan.md", "Plan", plan, artifact="plan.md"),
                   part("context_pack.md", "Enrich", "Requirement " * 90, artifact="context_pack.md"),
                   part("Решение пользователя", "Owner", "Preserve exact signature")])


@pytest.mark.parametrize("pi", [False, True])
def test_document_versions_and_history(tmp_path, monkeypatch, pi):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    sid = f"date_{uuid4()}.jsonl" if pi else str(uuid4())
    paths = {name:"run/"+name for name in docs.DOCUMENTS}
    original = message("Old version " * 90)
    full, rows, sent = docs.prepare(original, {}, paths, set(), pi=pi)
    assert full == original and [r["mode"] for r in rows] == ["full", "full"]
    path = journal(tmp_path, tmp_path, sid, full, pi)
    previous = docs.receipt(dict(session_id=sid), "model", sent, full)

    def history(state=previous, model="model", workspace=tmp_path):
        return docs.verified_history(state, workspace, tmp_path if pi else None, model)

    assert not history(model="other")
    assert not history(workspace=tmp_path/"other")
    assert history(dict(previous,remaining_context=40)) == {docs.digest(full)}
    assert not history(dict(previous,last_message="other"))
    changed = "New version " * 90
    outgoing, rows, _ = docs.prepare(message(changed), previous, paths, history(), pi=pi)
    assert [r["mode"] for r in rows] == ["full", "history"]
    assert changed in outgoing and "Requirement " not in outgoing
    assert "Original task" in outgoing and "Preserve exact signature" in outgoing
    assert ("read_artifact" if pi else "run/context_pack.md") in outgoing
    assert len(message(changed)) - len(outgoing) == sum(r["omitted"] for r in rows)
    assert docs.prepare(full, previous, paths, set(), pi=pi)[0] == full
    original_bytes = path.read_bytes()
    path.write_bytes(original_bytes.replace(b"Old version", b"bad version"))
    assert not history()
    for event in ([dict(type="compaction",parentId="a"), dict(type="message",parentId="branch")]
                  if pi else [dict(type="compacted"), dict(type="event_msg",payload=dict(type="thread_rolled_back"))]):
        path.write_bytes(original_bytes + json.dumps(event).encode())
        assert not history()
    path.write_bytes(original_bytes + b"{")
    assert not history()
    path.unlink()
    assert history() is None


@pytest.mark.parametrize("pi", [False, True])
@pytest.mark.parametrize("lost", [False, True])
def test_executor_resumes_with_verified_inputs_only(case, tmp_path, monkeypatch, pi, lost):
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    monkeypatch.setenv("CODEX_HOME",str(tmp_path))
    runner = PiRunner(tmp_path)
    case.engine.runner = runner
    if pi:
        runner.catalog = {"fixture":["demo"]}
        runner.default_model = "pi/fixture/demo"
    case.enable("plan","build","review")
    case.cfg["phases"]["review"]["settings"].update(roles=["correctness"],clean_runs_required=1)
    plan = "Complete requirement R1. " * 80

    def run(**kwargs):
        result = case.run_model(**kwargs)
        if "Planning engine" in kwargs["prompt"]:
            result["text"] = plan
        if kwargs["writable"]:
            sid = f"date_{uuid4()}.jsonl" if pi else str(uuid4())
            result["session_id"] = sid
            if not lost:
                journal(runner.home if pi else tmp_path, kwargs["workspace"], sid, kwargs["prompt"], pi)
        usage = dict(input_tokens=500,output_tokens=25)
        result["pi" if pi else "cli"] = dict(usage=[usage] if pi else usage,context_window=64000)
        return result

    monkeypatch.setattr(runner, "_invoke", lambda body,on_event: run(**body))
    monkeypatch.setattr("wf_composer.pi_runner.run_codex",run)
    rid = case.start(init_git=True,allow_empty_commit=True)
    case.wait(rid,"done")
    requests = [recorded_request(case.store,rid,"build",e["payload"]["call_id"])["request"]
                for e in case.engine.events(rid) if e["kind"]=="call_started"]
    assert [r["stage"] for r in requests] == ["plan","build","classification","review"]
    assert "Scale the document" in case.calls[0]["prompt"]
    assert plan.strip() in case.calls[1]["prompt"] and plan.strip() in case.calls[3]["prompt"]
    assert (plan.strip() in case.calls[2]["prompt"]) == lost
    assert requests[2]["resumed"] != lost
    assert requests[2].get("session_restored",False) == lost
    assert requests[2]["documents"][0]["mode"] == ("full" if lost else "history")
    assert requests[3]["documents"][0]["mode"] == "full"
    assert "".join(p["before"]+p["text"] for p in requests[2]["parts"]) == case.calls[2]["prompt"]


def test_repeated_stage_inputs_need_the_same_verified_message():
    def request(stage, phase="test_first"):
        return Prompt([part("Инструкция роли", phase, "Use only confirmed cases. " * 10),
                       part("Задача", "Task", "Original task. " * 10),
                       part("Текущая Story", "JSON", "Current story: " + "Long description. " * 10),
                       part("Задание", "Composer", stage)])

    graph, _, docs_sent = docs.prepare(request("Design tests"), {}, {}, set(), reuse_inputs=True)
    state = {"documents": docs_sent}
    full = request("Write tests")
    for history in (set(), {"unrelated"}):
        assert docs.prepare(full, state, {}, history, reuse_inputs=True)[0] == full
    verified = {docs.digest(graph)}
    short, rows, _ = docs.prepare(full, state, {}, verified, reuse_inputs=True)
    assert "Write tests" in short and "Original task." not in short and "Use only confirmed" not in short
    assert len(rows) == 3 and all(row["mode"] == "history" for row in rows)
    # A new phase always receives its own role instructions, even for identical text.
    build, _, _ = docs.prepare(request("Implement", "build"), state, {}, verified, reuse_inputs=True)
    assert "Use only confirmed" in build
    assert docs.prepare(full, state, {}, verified, reuse_inputs=False)[0] == full


def test_previous_length_stop_starts_a_clean_session(tmp_path):
    sid = f"date_{uuid4()}.jsonl"
    full, _, sent = docs.prepare(message("old"), {}, {}, set(), pi=True)
    file = journal(tmp_path, tmp_path, sid, full, True)
    previous = docs.receipt({"session_id":sid}, "pi/model", sent, full)
    with file.open("a", encoding="utf-8") as data:
        data.write(json.dumps({"type":"message","parentId":"a","id":"b",
                               "message":{"role":"assistant", "stopReason":"length"}}) + "\n")
    assert docs.verified_history(previous, tmp_path, tmp_path, "pi/model") is None


@pytest.mark.parametrize("kind,repeat_failure", [("context", False), ("length", False), ("length", True)])
def test_pi_restores_full_artifacts_on_a_resumed_context_error(case, tmp_path, monkeypatch, kind, repeat_failure):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    runner = PiRunner(tmp_path)
    runner.catalog = {"fixture":["demo"]}
    runner.default_model = "pi/fixture/demo"
    case.engine.runner = runner
    case.enable("plan","build")
    plan = "Approved requirement. " * 79
    seen = []
    def invoke(body, on_event):
        prompt = body["prompt"]
        if "Planning engine" in prompt:
            return dict(text=plan, status="ok")
        if "Classify changes" in prompt:
            seen.append(body)
            if len(seen) == 1 or repeat_failure:
                return dict(status="failed", diagnostic={"kind":kind}, error="Provider could not finish",
                            session_id=body["session_id"])
        result = case.run_model(**body)
        session_id = f"date_{uuid4()}.jsonl"
        journal(runner.home,body["workspace"],session_id,prompt,True)
        result.update(session_id=session_id, pi={"usage":[{"input_tokens":800,"output_tokens":10}],"context_window":64000})
        return result
    monkeypatch.setattr(runner, "_invoke", invoke)
    rid = case.start(init_git=True,allow_empty_commit=True)
    if repeat_failure:
        case.wait(rid,"waiting","operation_failed")
    else:
        case.wait(rid,"done")
    assert len(seen)==2 and seen[0]["session_id"] and seen[1]["session_id"] is None
    assert plan.strip() not in seen[0]["prompt"] and plan.strip() in seen[1]["prompt"]
    assert sum(bool(c["writable"]) for c in case.calls) == 1
