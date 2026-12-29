"""Fresh phase entrances and on-demand journal access across the two adapters."""
import json
import sys
from pathlib import Path
from uuid import uuid4

import pytest
import test_artifact_revision as support
from test_session_documents import journal

from wf_composer.journal_tools import enabled, permissions
from wf_composer.pi_runner import PiRunner
from wf_composer.story_journal import query

case = support.case


@pytest.mark.parametrize("pi", [False, True])
def test_auto_isolated_at_return_with_original_evidence(case, tmp_path, monkeypatch, pi):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    runner = PiRunner(tmp_path)
    if pi:
        runner.catalog = {"fixture":["demo"]}
        runner.default_model = "pi/fixture/demo"
    case.engine.runner = runner
    case.enable("build","verify","review")
    case.cfg["phases"]["verify"]["settings"].update(post_code=False, checks=["lint"])
    case.cfg["phases"]["review"]["settings"].update(roles=["correctness"],clean_runs_required=1)
    runs, classifications, choices = [], [], iter(["build","review"])
    note = "A durable decision about test coverage."
    def respond(body, on_event):
        p = body["prompt"]
        if pi:
            assert "story_overview" in body["storyTools"]
        if "Verify · анализ результатов" in p:
            assert not body.get("session_id")
            return dict(text=json.dumps(dict(route=next(choices),reason="Do not discard the earlier fixture")),status="ok")
        if "Classify changes" in p:
            classifications.append(body.get("session_id"))
        if "Implement this story" in p:
            runs.append(body)
            assert not body.get("session_id")
            if len(runs) == 1 and pi:
                original = on_event.story_query("story_note", {"text":note})
                assert original["saved"]
                assert on_event.story_query("story_note", {"text":note}) == original
                assert on_event.story_query("story_note", {"text":"Updated constraint"})["id"] != original["id"]
            if len(runs) == 2:
                assert "Original return" in p and "Do not discard the earlier fixture" in p
                assert "Updated first.txt" in p and Path(body["workspace"],"first.txt").is_file()
                assert note not in p
                if pi:
                    found = on_event.story_query("story_search", {"query":"durable decision"})
                    entry = found["items"][0]
                    assert on_event.story_query("story_read",{"id":entry["id"]})["text"]==note
                    assert on_event.story_query("story_read",{"name":"implementation.md"})["text"]=="Updated first.txt"
        result = case.run_model(**body)
        if body["writable"]:
            sid = f"date_{uuid4()}.jsonl" if pi else str(uuid4())
            result["session_id"] = sid
            journal(runner.home if pi else tmp_path, body["workspace"], sid, p, pi)
        return result

    monkeypatch.setattr(runner, "_invoke", respond)
    monkeypatch.setattr("wf_composer.pi_runner.run_codex",lambda on_event,**body:respond(body,on_event))
    cmd = dict(purpose="lint",language="python",argv=[sys.executable,"-c","print('lint')"])
    rid = case.start(init_git=True,allow_empty_commit=True,commands=[cmd])
    case.wait(rid,"done",timeout=60)
    assert len(runs)==len(classifications)==2 and all(classifications) and len(set(classifications))==2
    assert len(query(case.store,rid,None,dict(action="list",name="implementation.md"))["items"])==2
    if pi:
        log=case.engine.events(rid)
        assert any(e["kind"]=="story_access" for e in log)
        assert len([e for e in log if e["kind"]=="story_note"]) == 2
        assert all("text" not in e["payload"] for e in log if e["kind"]=="story_note")


def test_cli_tool_calls_use_original_work_and_do_not_repeat_notes(case):
    case.enable("plan")
    sent = []
    def cli(**kwargs):
        sent.append(kwargs["prompt"])
        if len(sent)==1:
            assert "story_tool" in sent[0]
            text=json.dumps({"story_tool":"story_note","args":{"text":"Decision saved in Plan"}})
        elif len(sent)==2:
            text=json.dumps({"story_tool":"story_search","args":{"query":"Decision saved"}})
        else:
            assert "Decision saved in Plan" in sent[-1]
            text="Done"
        return dict(text=text,status="ok",session_id="planning")
    case.engine.runner=cli
    rid=case.start()
    case.wait(rid,"done")
    assert len(sent)==3
    assert query(case.store,rid,None,dict(section="notes"))["total"]==1


def test_restricted_tools_stay_restricted():
    cfg={"phases":{"build":{"model":"cli/default","model_options":{"executor":{"disabled_tools":["story_note","read_artifact"]}}}}}
    assert permissions(cfg,"build","revision","executor")==()
    assert not enabled("verify","command")
    assert not enabled("verify","environment_recovery")
    assert enabled("review","review",["read_artifact"])==("story_note",)
    assert "story_read" not in enabled("review","review",["story_read"])
