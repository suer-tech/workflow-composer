"""Verify owns the live map. Only an agent can send it back from Review."""
import json
from pathlib import Path
import sys

import pytest

from test_artifact_revision import calls
from test_pipeline_quality import Context
from test_transition_context import case, text
from wf_composer.phase_quality import execute_quality
from wf_composer.story_journal import query
from wf_composer.transition_preview import preview


ORIGINAL = "flowchart TD\nA[Input] --> B[Valid]"
UPDATED = ORIGINAL + "\nA --> C[Invalid]"
REVISED = UPDATED + "\nA --> D[Empty]"


@pytest.mark.parametrize("selection", ["full", "reuse"])
def test_review_corrects_the_map_on_the_existing_implementation(case, selection):
    case.enable("test_first", "build", "verify", "review")
    phases = case.cfg["phases"]
    phases["test_first"]["settings"]["cfg"] = True
    phases["verify"]["settings"].update(update_map=True, checks=["test"])
    phases["review"]["settings"].update(roles=["test_completeness"], clean_runs_required=1)
    counter = case.root / "measurements"
    command = {"purpose":"test", "language":"python", "argv":[sys.executable, "-c",
               f"open({str(counter)!r},'a').write('x')"]}
    seen = []

    def agent(**kwargs):
        prompt = kwargs["prompt"]
        seen.append(kwargs)
        if "Design tests for the story" in prompt:
            answer = ORIGINAL
        elif "Write runnable tests" in prompt:
            Path(kwargs["workspace"], "test_input.py").write_text("def test_input(): assert True")
            answer = "Initial test design"
        elif "Достроить карту ветвлений." in prompt:
            answer = REVISED if "Missing empty input" in prompt else UPDATED
        elif "Пример элемента checks" in prompt:
            assert REVISED in prompt
            spec, = json.loads(next(line for line in prompt.splitlines()
                                    if line.startswith('[{"id":') and '"runner":' in line))
            choice = dict(id=spec["id"], mode=selection)
            if selection == "reuse":
                choice["attempt_id"] = spec["reuse"][0]["attempt_id"]
            answer = json.dumps(dict(reason="Reassessed the map and original scope", checks=[choice]))
        elif "Review the current story changes" in prompt and REVISED not in prompt:
            answer = json.dumps(dict(verdict="reject", feedback="Missing empty input", kind="evidence"))
        elif "Review · анализ заключений" in prompt:
            answer = json.dumps(dict(route="verify", reason="Missing empty input"))
        else:
            return case.run_model(**kwargs)
        return dict(status="ok", text=answer)

    case.engine.runner = agent
    rid = case.start(init_git=True, allow_empty_commit=True, commands=[command])
    case.wait(rid, "done", timeout=80)
    stages = calls(case, rid)
    assert [s for s in stages if s != "environment_setup"] == [
        "cfg", "tests", "build", "classification", "update_map", "verify_analysis",
        "review", "review_analysis", "update_map", "verify_scope", "verify_analysis", "review"]
    requests = list(zip(stages, seen, strict=True))
    maps = [x for s,x in requests if s == "update_map"]
    assert all(not x["writable"] and not x["session_id"] for x in maps)
    assert ORIGINAL in maps[0]["prompt"] and "Initial test design" in maps[0]["prompt"]
    assert UPDATED in maps[1]["prompt"] and "Missing empty input" in maps[1]["prompt"]
    assert all(ORIGINAL in x["prompt"] for s,x in requests if s in ("tests","build"))
    assert all("route=verify" in x["prompt"] for s,x in requests if s in ("review", "review_analysis"))
    for stage in ("verify_analysis","review"):
        first, second = [x["prompt"] for s,x in requests if s == stage]
        assert UPDATED in first and REVISED in second
    assert counter.read_text() == ("x" if selection == "reuse" else "xx")
    if selection == "reuse":
        for stage in ("verify_analysis","review"):
            assert "reused_from" in [x["prompt"] for s,x in requests if s == stage][-1]
    history = query(case.store, rid, case.task["id"], {"name":"test_paths.md"})["items"]
    assert [(r["version"],r["phase"]) for r in history] == [(3,"verify"),(2,"verify"),(1,"test_first")]
    assert [query(case.store, rid, case.task["id"], {"action":"read", "id":r["id"]})["text"]
            for r in history] == [REVISED, UPDATED, ORIGINAL]


def test_first_verify_without_test_first_and_resuming_a_completed_step(tmp_path):
    ctx = Context(tmp_path)
    ctx.config["phases"]["verify"]["settings"].update(update_map=True, checks=[], post_code=True)
    ctx.check_workspace = lambda: None
    ctx.phase = "verify"
    calls = []

    def agent(prompt, **kwargs):
        calls.append(kwargs["stage"])
        if kwargs["stage"] == "update_map":
            assert "Исходной карты нет" in prompt
            return UPDATED
        assert UPDATED in prompt
        (tmp_path / "test_answer.py").write_text("def test_answer(): assert True")
        return "Test design"

    ctx.call = agent
    ctx.state = {}
    ctx.item = {}
    result = execute_quality(ctx, "Verify")
    assert result["evidence"]["branch_map"]["status"] == "created"
    ctx.item["recheck"] = True
    execute_quality(ctx, "Verify")
    assert calls == ["update_map", "tests"]


def test_invalid_response_keeps_original_and_unchanged_response_avoids_duplicate(tmp_path):
    ctx = Context(tmp_path)
    ctx.config["phases"]["verify"]["settings"].update(update_map=True, checks=[])
    ctx.check_workspace = lambda: None
    ctx.files["test_paths.md"] = ORIGINAL
    ctx.replies = ["broken", ORIGINAL]
    with pytest.raises(ValueError, match="Verify needs a Mermaid"):
        execute_quality(ctx, "Verify")
    assert ctx.files["test_paths.md"] == ORIGINAL and "branch_map" not in ctx.data
    writes = []
    ctx.artifact = lambda name, content: writes.append(name)
    assert execute_quality(ctx, "Verify")["branch_map"]["status"] == "unchanged"
    assert "test_paths.md" not in writes


def test_map_preview_is_read_only_and_downstream_agents_see_updated_map(case):
    case.enable("test_first", "build", "verify", "review")
    phases = case.cfg["phases"]
    phases["test_first"]["settings"]["cfg"] = True
    args = dict(config=case.cfg, source="verify", target="verify", scenario="incoming")
    def request(**options):
        return preview(case.app, case.task, {**args, **options})
    assert "inactive" in request(step="update_map")
    phases["verify"]["settings"]["update_map"] = True
    phases["verify"]["model"] = "pi/local/fixture"
    mapping = request(step="update_map")
    assert "Схема тестов" in text(mapping) and "Достроить карту ветвлений." in text(mapping)
    assert not mapping["resumed"] and "выбранные тесты, линтер" not in text(mapping)
    assert mapping["parameters"]["session"] == "fresh"
    assert "project_diff" in mapping["tools"] and "read_artifact" in mapping["tools"]
    assert not set(mapping["tools"]).intersection({"edit", "write", "run_check"})
    for recipient in [dict(step="verify_scope"), {}, dict(reviewer="judge",gate=True,scenario="gate"),
                      dict(source="review",target="review",reviewer="test_completeness"),
                      dict(source="review",target="review",step="review_analysis")]:
        assert "Карта ветвлений после сверки" in text(request(**recipient))
