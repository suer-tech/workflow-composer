"""Large OCR evidence remains reachable without storing payloads in the run."""
import json
from uuid import uuid4

import pytest

from wf_composer import ocr_coverage, ocr_source, ocr_tools


def example(**changes):
    return dict(id=str(uuid4()), profile="rtk", text="original", fields={"name": None}, events=[]) | changes


def test_long_text_and_fields_resume_without_mixing_other_documents(monkeypatch):
    text = "Служебное слово 🔎" * 81500 + "КОНЕЦ"
    fields = {"items": [{"value": "тест" * 1000, "line": i} for i in range(130)]}
    primary = example(text=text, fields=fields)
    other = dict(primary, id=str(uuid4()))
    monkeypatch.setattr(ocr_source, "_read", lambda *a: [other if a[-1]["ids"] == [other["id"]] else primary])
    initial = ocr_tools.initial_payload(primary)
    assert initial["text_pages"] > 12 and initial["fields_pages"] > 12
    data = {"ocr_report": {}, "ocr_limits": {"refs": [primary["id"], other["id"]], "calls": 0}}
    reader = ocr_tools.Investigation.resume(None, "p", data["ocr_limits"], data=data)
    parts = [initial["text"]]
    for n in range(1,initial["text_pages"] - 1):
        response = reader("get_document", {"page": n})
        assert response["more_pages"] and response["offset"] == len("".join(parts))
        parts.append(response["text"])
    ocr_coverage.assess(data, primary, True)
    assert len(data["ocr_report"]["gaps"]) == 2
    pieces = [initial["fields_fragment"]]
    for n in range(1,initial["fields_pages"]):
        pieces.append(reader("get_processing", {"page": n})["fragment"])
    assert json.loads("".join(pieces)) == fields
    assert len(data["ocr_report"]["gaps"]) == 1
    last = initial["text_pages"] - 1
    reader("get_document", {"ref": 1, "page": last})
    assert not data["ocr_report"]["proof"]
    serialized = json.dumps(data, ensure_ascii=False)
    assert "Служебное" not in serialized and "тест" not in serialized
    data = json.loads(serialized)
    reader = ocr_tools.Investigation.resume(None, "p", data["ocr_limits"], data=data)
    response = reader("get_document", {"page": last})
    assert not response["more_pages"] and "".join(parts) + response["text"] == text
    assert data["ocr_report"]["proof"] and ocr_coverage.complete_source(data, primary["id"])
    assert "error" in reader("get_document", {"page": last+1})
    ocr_coverage.assess(data, dict(primary, text="X"+text[1:]), True)
    assert not data["ocr_report"]["proof"]


def test_no_legacy_preview_cutoff_or_call_budget():
    primary = example(text="я" * 91959)
    assert ocr_tools.initial_payload(primary)["text"] == primary["text"]
    reader = ocr_tools.Investigation(None, "p", primary)
    for _ in range(17):
        assert reader("get_document", {})["text"] == primary["text"]
    for arg in ({"ref": 10}, {"page": -1}, {"page": True}, {"offset": 1}):
        assert "error" in reader("get_document", arg)


@pytest.mark.parametrize("kind", ["fields","validation_result","field_presence","extraction_review"])
def test_late_event_pages_and_snapshot_after_1600(monkeypatch, kind):
    primary = example(more_events=True)
    data = {"ocr_report": {}}
    ocr_coverage.assess(data, primary, True)
    index = 1601
    field = "fields" if kind=="fields" else "detail"

    def read(_store, _pid, args):
        if "snapshot" in args:
            page = args["page"]
            return [dict(primary, selection=dict(snapshot=index, at="time", step=kind,
                    page=page, pages=13, more_pages=page<12, **{field: {"value": "sample"}}))]
        n = args["offset"] // 160
        events = [dict(snapshot=index, at="time", step=kind, omitted=True)] if n==10 else [dict(step="log")]
        return [dict(primary, events=events, more_events=n<10)]

    monkeypatch.setattr(ocr_source, "_read", read)
    reader = ocr_tools.Investigation(None, "p", primary, data=data)
    for n in range(10,1,-1):
        reader("get_trace", {"page": n})
    reader("get_trace", {"page": 1, "field": "date"})
    assert not data["ocr_report"]["proof"]
    reader("get_trace", {"page": 1})
    assert "1601" in data["ocr_report"]["gaps"][0]
    for n in range(13):
        assert reader("get_trace", {"snapshot": index, "page": n})[field]
        assert data["ocr_report"]["proof"] == (n == 12)
    assert "sample" not in json.dumps(data)
