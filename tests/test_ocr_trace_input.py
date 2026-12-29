"""Reproduce the long retry trace using synthetic fields and no connection."""
from datetime import datetime
import json
import re
from types import SimpleNamespace

from wf_composer import ocr_coverage, ocr_gate, ocr_history, ocr_source, ocr_tools
from test_factory import local  # noqa: F401


class Query:
    def __getattr__(self, _name):
        return self

    def __call__(self, *_args):
        return self


def source(count, limit):
    rows = [SimpleNamespace(step_name="fields", payload=dict(artifact="sealed", event_id=str(i)),
                            created_at=datetime.now(), status="ok") for i in range(count)]
    source = ocr_source._READER
    env = dict(json=json, re=re, args=dict(ids=["run"], limit=limit), select=Query(), PipelineEvent=Query(),
               StructuredVersion=Query(), TextVersion=Query(), db=SimpleNamespace(scalars=lambda _: rows),
               trace_store=SimpleNamespace(read_private=lambda *args: dict(
                   fields={"stable": "s" * 3000, "changing": args[1], "token": "private"})))
    exec(source[source.index("def clean"):source.index("with repository.get_session()")], env)
    env["version"] = lambda *_args: "test"
    return env["snapshot"](SimpleNamespace(id="run", profile_id="p", status="done", document_id=1,
                                           started_at=None, finished_at=datetime.now(), retry_count=3))


def test_one_document_keeps_all_thirteen_retry_snapshots_and_filters_secrets():
    row = source(13, 1)
    assert len(row["events"]) == 13 and "private" not in json.dumps(row)
    assert all("detail" in e for e in row["events"])
    data = {"ocr_report": {}}
    ocr_coverage.assess(data, row, True)
    assert data["ocr_report"]["proof"]
    # Oversized traces and batch collection still require explicit reads.
    for row in (source(30, 1), source(13, 10)):
        ocr_coverage.assess(data, row, True)
        assert not data["ocr_report"]["proof"] and data["ocr_report"]["gaps"]


def test_trace_references_are_lossless_for_null_false_and_changed_metadata():
    values = [None, False, 0, 0, 0]
    events = [dict(snapshot=10-i, step="fields", detail=dict(fields={
        "common": {"value": "same"}, "x": {"value": v, "attempt": int(i == 4)}}))
        for i, v in enumerate(values)]
    events.append(dict(step="fields", snapshot=5, omitted=True))
    out = ocr_tools.compact_events(events)
    assert out[1]["detail"]["fields"]["x"]["value"] is False
    assert type(out[2]["detail"]["fields"]["x"]["value"]) is int
    assert out[3]["detail_same_as_snapshot"] == 8
    assert out[4]["detail"]["fields"]["x"]["attempt"] == 1
    assert out[4]["unchanged_fields"] == {"10": ["common"]}
    assert out[5] == events[5]
    assert "detail" in events[3] and "common" in events[1]["detail"]["fields"]


def test_version_layer_uses_only_event_metadata_and_reuses_comparison(monkeypatch, tmp_path):
    calls = []
    def compare(path, revisions, profile):
        calls.append((path, revisions, profile))
        return {"status": "ok", "diff": "example-change"}
    monkeypatch.setattr(ocr_history, "comparison", compare)
    ctx = SimpleNamespace(ocr_reader=SimpleNamespace(primary=dict(
        id="run", events=[{"revision": "112233445566aa"}, {"revision": "HEAD"}], profile="p")),
        task={"ocr_run_id": "run", "prompt": "abcdef1"}, workspace=tmp_path, state={})
    assert "example-change" in ocr_gate.version_layer(ctx)["text"]
    assert "example-change" in ocr_gate.version_layer(ctx)["text"]
    assert calls == [(tmp_path, ["112233445566"], "p")]
    assert ctx.state == {}
    del ctx.ocr_reader
    assert ocr_gate.version_layer(ctx) is None


def test_independent_context_and_route_judges_receive_revision_once(local, monkeypatch):  # noqa: F811
    from test_factory_route import proposal
    from test_factory_reliability import finished
    from test_ocr_gate import PASS, diagnosis, launch, stages
    monkeypatch.setattr(ocr_history, "comparison", lambda *_: {"diff": "history-probe-1"})
    app, rid, calls, _ = launch(local, monkeypatch, [
        diagnosis(), PASS, "context", PASS, proposal("normal", "no_defect"), dict(PASS, route="normal")
    ], research=True, automation="auto", downstream=("plan",))
    state = finished(app, rid)
    assert state["status"] == "done"
    counts = {name: str(call["prompt"]).count("history-probe-1")
              for name, call in zip(stages(app, rid), calls, strict=True)}
    for stage in ("ocr_agent", "ocr_gate", "gate", "route", "route_gate"):
        assert counts[stage] == 1
