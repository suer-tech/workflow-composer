"""Exercise JSON tool turns without opening a server, OCR connection or model."""

import json
from contextlib import closing
from uuid import uuid4

import pytest

from wf_composer import knowledge, ocr_coverage, ocr_source, ocr_tools, projects
from wf_composer.config import factory_preset
from wf_composer.engine_context import RunContext
from wf_composer.engine_storage import load_run
from wf_composer.phase_content import _diagnose_ocr
from wf_composer.pipeline import Engine
from wf_composer.store import Store


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    store = Store(tmp_path / "store.sqlite")
    project = projects.open_project(store, tmp_path / "repo")
    task = projects.create_task(store, project["id"], "Investigate the synthetic case")
    engine = Engine(store, runner=lambda **kwargs: pytest.fail("Missing model fixture"))
    monkeypatch.setattr(engine, "_launch", lambda rid: None)
    cfg = factory_preset("fast")
    for phase, spec in cfg["phases"].items():
        spec["enabled"] = phase == "enrich"
    cfg["phases"]["enrich"]["settings"].update(ocr_agent=True, use_kb=False)
    rid = engine.start(task["id"], cfg)
    with closing(store.connect()) as db:
        row, state = load_run(db, rid)
    uid = str(uuid4())
    state["task"]["ocr_run_id"] = uid
    state["ocr_refs"] = [uid]
    primary = {"id": uid, "profile": "fixture", "text": "private-primary", "fields": {"n": 0}, "events": []}
    monkeypatch.setattr(ocr_source, "_read", lambda *args: [primary])
    return RunContext(engine, row, state)


@pytest.mark.parametrize("role,session", [("executor", True), ("executor", False), ("reviewer", True)])
def test_ocr_cli_continues_across_distinct_pages(ctx, monkeypatch, role, session):
    prompts = []
    sid = str(uuid4()) if session else None

    pages = ["private-primary", *(f"private-page-{n:02}" for n in range(1, 31))]
    monkeypatch.setattr(ocr_coverage, "DOCUMENT_PAGE", len(pages[0]))
    primary = {"id": ctx.task["ocr_run_id"], "profile": "fixture", "text": "".join(pages), "fields": {"n": 0}}
    monkeypatch.setattr(ocr_source, "_read", lambda *args: [primary])

    def runner(prompt, session_id, **kwargs):
        n = len(prompts)
        assert session_id == (sid if n else None)
        prompts.append(prompt)
        assert n <= 30
        if n:
            assert f"private-page-{n:02}" in prompt
            assert prompt.count("private-page-") == (1 if session else min(n, 2))
        elif role == "executor":
            assert "private-primary" in prompt and "private-page-" not in prompt
        if n == 30:
            answer = (
                {"verdict": "confirmed", "summary": "Synthetic result"}
                if role == "executor"
                else {"verdict": "pass"}
            )
        else:
            answer = {"ocr_tool": "get_document", "args": {"page": n + 1}}
        return {"status": "ok", "text": json.dumps(answer), "session_id": sid}

    ctx.engine.runner = runner
    if role == "executor":
        _diagnose_ocr(ctx, ctx.config["phases"]["enrich"]["settings"])
        assert ctx.data["ocr_report"]["verdict"] == "confirmed"
    else:
        result = ctx.call("Review diagnosis", role="reviewer", reviewer="judge", stage="ocr_gate")
        assert json.loads(result)["verdict"] == "pass"
    assert len(prompts) == 31
    assert ocr_tools.DOCUMENT_GUIDE in prompts[0]
    with closing(ctx.engine.store.connect()) as db:
        persisted = [
            r[0] for r in db.execute("SELECT payload FROM events UNION ALL SELECT state_json FROM runs")
        ]
    assert all("private-page-" not in item and "private-primary" not in item for item in persisted)


@pytest.mark.parametrize("failure", ["repeat", "errors"])
def test_ocr_cli_stops_without_progress(ctx, monkeypatch, failure):
    pages = []

    def read(self, name, args):
        pages.append(args["page"])
        self.last_read = {}
        return {"error": "Source unavailable"} if failure == "errors" else {"text": "same page"}

    def runner(**kwargs):
        assert len(pages) < 6
        page = len(pages) if failure == "errors" else 0
        return {"status": "ok", "text": json.dumps({"ocr_tool": "get_document", "args": {"page": page}})}

    monkeypatch.setattr(ocr_tools.Investigation, "__call__", read)
    ctx.engine.runner = runner
    with pytest.raises(ValueError, match="не дали новых данных"):
        _diagnose_ocr(ctx, ctx.config["phases"]["enrich"]["settings"])
    assert ctx.item["bad_call"] and "ocr_report" not in ctx.data


def test_ocr_cli_does_not_spend_or_extend_knowledge_limit(ctx, monkeypatch):
    seen = []

    def runner(**kwargs):
        return {
            "status": "ok",
            "text": json.dumps(
                {"read_knowledge": "*"} if seen else {"ocr_tool": "get_processing", "args": {}}
            ),
        }

    def read(self, name, args):
        seen.append(name)
        self.last_read = {}
        return {"status": "done"}

    monkeypatch.setattr(ocr_tools.Investigation, "__call__", read)
    monkeypatch.setattr(knowledge, "tool_enabled", lambda *args: True)
    monkeypatch.setattr(knowledge, "read", lambda *args: seen.append("kb") or {"index": []})
    ctx.engine.runner = runner
    with pytest.raises(ValueError, match="лимит обращений к базе знаний"):
        _diagnose_ocr(ctx, ctx.config["phases"]["enrich"]["settings"])
    assert seen == ["get_processing"] + ["kb"] * 12
