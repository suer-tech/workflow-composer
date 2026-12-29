"""Offline contracts for notification metadata, linked runs and sensitive values."""
import json
from uuid import uuid4

import pytest

from test_factory import local  # noqa: F401
from test_factory_reliability import finished
from test_ocr_gate import diagnosis, launch, PASS, stages
from wf_composer import factory_stats, ocr_exchanges, ocr_gate, ocr_source, redaction


@pytest.mark.parametrize("heading", ["Ошибка", "Нужна проверка", "Field not found"])
def test_signal_comes_from_machine_tag_not_display_text(heading):
    task = {"prompt": f"🔴 {heading} · validation:case_number\nСм. validation:other"}
    assert factory_stats.signature(task, {"profile": "rtk"}) == ("rtk", "case_number")


def test_target_is_grounded_in_field_ids_and_the_model_can_leave_it_open():
    data = {"fields": {"case_number": {"value": None}, "date": {"value": "private"}}}
    task = {"prompt": "#OCR123 🟠 Пропуск «Номер дела»"}
    for invalid in [None, "arbitrary", {}, False, "../date", "date\n"]:
        facts = dict(ocr_gate.observations(data, invalid), profile="rtk")
        assert "target_field" not in facts
        assert factory_stats.signature(task, facts, statistics=False) == ("rtk", "")
    facts = dict(ocr_gate.observations(data, "date"), profile="rtk")
    assert factory_stats.signature(task, facts) == ("rtk", "date")
    assert "private" not in json.dumps(facts)


def test_agent_target_reaches_reviewer_and_statistics_in_one_diagnosis(local, monkeypatch):
    answer = dict(diagnosis(), target_field="a")
    app, rid, calls, _ = launch(local, monkeypatch, [answer, PASS], automation="auto")
    state = finished(app, rid)
    assert state["status"] == "done"
    assert stages(app, rid) == ["ocr_agent", "ocr_gate"]
    assert "target_field" in calls[0]["prompt"] and "target_field" in calls[1]["prompt"]
    assert factory_stats.overview(app.store, local[1])["rows"][0]["field"] == "a"


def test_identifiers_keep_order_and_exclude_unrelated_and_malformed_references():
    first, second, unrelated = [str(uuid4()) for _ in range(3)]
    msg = (f"document_id: {unrelated}\n"
           f"https://example.invalid/runs/{first.upper()}?document_id={unrelated}\n"
           f"pipeline_run_id = '{second}'\n"
           f"/trace {unrelated}extra\n/trace/{first}\n"
           f"https://example.invalid/documents/{unrelated}")
    assert ocr_source.identifiers(msg) == [first, second]
    assert ocr_source.identifiers(json.dumps({"pipeline_run_id": first})) == [first]


@pytest.mark.parametrize("source", [
    "OPENAI_API_KEY = 'testing private value'", "Authorization: Bearer\tprivate",
    "Cookie=private", "https://user:private@example.invalid",
    "-----BEGIN RSA PRIVATE KEY-----\nprivate\n-----END RSA PRIVATE KEY-----",
    "BEGIN PRIVATE KEY\nprivate", "sk-private123456", "ghp_private123456", "eyJheader.private.signature",
])
def test_local_and_remote_redaction_match_for_credentials(source):
    remote = {}
    code = ocr_source._READER
    exec(code[code.index("def clean"):code.index("def version(")], remote)
    assert redaction.sensitive(source)
    for result in (remote["clean"](source), ocr_source.redact(source),
                   redaction.mask(source), ocr_exchanges.sanitize(source)):
        assert "private" not in result


def test_address_and_plain_text_preserved_according_to_visibility():
    text = "файл https://example.invalid/case/123 данные"
    assert redaction.mask(text) == text
    assert "example.invalid" not in ocr_source.redact(text)
    assert redaction.mask("проверка\nbasic ") == "проверка\nbasic "
    assert redaction.mask("plain text") == "plain text"
