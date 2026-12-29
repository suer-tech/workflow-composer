"""Exercise the actual wire reader with synthetic rows, without a database or SSH."""
import base64
from contextlib import nullcontext
from datetime import datetime
import json
from types import SimpleNamespace
import zlib

import pytest

from wf_composer import ocr_source


class Query:
    """Keep SQL slice semantics so the lookahead row must be requested."""
    def __init__(self, column=None):
        self.column = column
        self.start = 0
        self.count = None

    def __getattr__(self, _name):
        return self

    def __call__(self, *_args):
        return self

    def limit(self, n):
        self.count = n
        return self

    def offset(self, n):
        self.start = n
        return self


def reader(events=(), *, text="example", fields=None, schema_events=()):
    run = SimpleNamespace(id="run", profile_id="p", status="done", document_id=1,
                          started_at=None, finished_at=datetime(2026, 1, 1), retry_count=0)
    rows = [SimpleNamespace(step_name=step, pipeline_run_id=run.id, status="ok", created_at=run.finished_at,
                            payload=dict(artifact="sealed", event_id=str(i), attempt=i,
                                         codes=["missing", {"authorization":"private-marker"}],
                                         model="example token=private-marker"))
            for i, (step, _) in enumerate(events)]
    rows.extend(SimpleNamespace(step_name="quality_signal", pipeline_run_id=run.id, status="schema_check",
                                created_at=run.finished_at, payload=payload) for payload in schema_events)
    runs, event, version, structured = Query(), Query(), Query(), Query()

    def scalars(query):
        items = [run] if query.column is runs else rows
        if query.column is runs:
            return SimpleNamespace(all=lambda: items[query.start:][:query.count])
        return items[query.start:][:query.count]

    def scalar(query):
        if query.column is event:
            return next(iter(scalars(query)), None)
        if query.column is version:
            return text
        assert query.column is structured
        return fields

    def read_private(uid, event_id, origin):
        assert (uid, origin) == ("run", "workflow-composer-read")
        return events[int(event_id)][1]

    def fetch(**args):
        frames = []
        db = SimpleNamespace(scalars=scalars, scalar=scalar)
        env = dict(json=json, zlib=zlib, base64=base64, args=dict(ids=["run"], limit=1, **args),
                   select=Query, Run=runs, PipelineEvent=event, TextVersion=version, StructuredVersion=structured,
                   repository=SimpleNamespace(get_session=lambda: nullcontext(db)),
                   trace_store=SimpleNamespace(read_private=read_private), print=frames.append)
        # Replace only the container imports. Run the batch selector and the wire encoder too.
        exec(ocr_source._READER.removeprefix(ocr_source._HEADER), env)
        wire = "".join(line.removeprefix("OCR_DATA=") for line in frames)
        data = zlib.decompress(base64.b64decode(wire, validate=True))
        assert b"private-marker" not in data
        result, = json.loads(data)
        return result
    return fetch


def test_schema_comparison_exposes_only_declared_technical_details():
    digest = "0123456789abcdef"
    row = reader(schema_events=[
        dict(codes=[digest], names=[], service="gateway"),
        dict(codes=[digest, "missing_key"], names=["hearing_date_candidates"], service="agent",
             value="private-marker"),
        dict(codes=[digest, "private-marker"], names=["invalid field"], service="agent"),
    ])()
    unavailable, rejected, clean = row["events"]
    assert "schema_issues" not in unavailable and "codes" not in unavailable
    assert rejected["schema_id"] == clean["schema_id"] == digest
    assert rejected["schema_issues"] == [dict(field="hearing_date_candidates", reason="missing_key")]
    assert clean["schema_issues"] == []


def test_large_document_and_structured_fields_survive_wire_encoding():
    text = "строка · 123 🗂\n" * 11500 + "конец"
    records = [{"value": i, "flags": [False, None], "token": "private-marker"} for i in range(175)]
    fields = {"amount": {"value": records, "secret": "private-marker"}, "tail": {"value": text}}
    row = reader(text=text, fields=fields)()
    assert len(text) > 150000 and row["text"] == text and not row["truncated"]
    assert row["fields"]["tail"]["value"] == text
    assert row["fields"]["amount"]["value"] == [{"value": i, "flags": [False, None]} for i in range(175)]


def test_credentials_are_redacted_before_transport_even_after_the_old_text_limit():
    text = "начало " * 4000 + "Bearer private-marker password=private-marker конец"
    row = reader(text=text)()
    assert row["text"].endswith("конец") and not row["truncated"]


@pytest.mark.parametrize("count", [160, 161, 320, 321])
def test_trace_uses_one_row_lookahead_and_absolute_snapshot_numbers(count):
    fetch = reader([("fields", {"fields": {"number": i}}) for i in range(count)])
    for offset in range(0, count, 160):
        row = fetch(offset=offset)
        assert row["more_events"] is (count > offset + 160)
        expected = list(range(offset, min(offset + 160, count)))[::-1]
        assert [e["snapshot"] for e in row["events"]] == expected
        assert all(e["codes"] == ["missing", {}] for e in row["events"])
        assert [e["detail"]["fields"]["number"] for e in row["events"]] == expected
    tail = fetch(snapshot=count - 1, page=0)["selection"]
    assert tail["fields"]["number"] == count - 1


@pytest.mark.parametrize(("step", "key", "field"), [
    ("fields", "fields", "values"),
    ("model_parsed", "result", "values"),
    ("validation_result", "detail", "issues"),
    ("extraction_review", "detail", "validation_issues"),
])
def test_can_read_every_page_of_an_omitted_event(step, key, field):
    data = [{"field_name": f"field_{i}", "message": "причина " * 230, "cookie": "private-marker"}
            for i in range(150)]
    values = {field: data, "status": "done"}
    payload = values if key == "detail" else {key: values}
    fetch = reader([(step, payload)])
    event, = fetch()["events"]
    assert event["omitted"] and "detail" not in event
    index = event["snapshot"]
    first = fetch(snapshot=index, page=0)["selection"]
    assert first["pages"] > 10
    assembled, fragments = {}, ""
    for number in range(first["pages"]):
        page = first if not number else fetch(snapshot=index, page=number)["selection"]
        assert (page["snapshot"], page["step"], page["page"]) == (index, step, number)
        assert page["more_pages"] is (number + 1 < first["pages"])
        if "fragment" in page:
            assert page["field"] == field and page["offset"] == len(fragments)
            fragments += page["fragment"]
        else:
            assembled.update(page[key])
    assert assembled["status"] == "done"
    assert json.loads(fragments) == [{"field_name": f"field_{i}", "message": "причина " * 230}
                                     for i in range(150)]
    assert "error" in fetch(snapshot=index, page=first["pages"])["selection"]
