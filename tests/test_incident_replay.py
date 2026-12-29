import json
from types import SimpleNamespace

import pytest

from test_artifact_revision import calls
from test_verify_routing import engine_case, state  # noqa: F401
from wf_composer import config, ocr_replay, ocr_replay_runner, verify_evidence


@pytest.mark.parametrize("enabled", [None, False, True])
def test_switch_alone_controls_replay_and_report(case, enabled):
    case.enable("build", "verify", "review")
    cfg = case.cfg["phases"]["verify"]
    cfg["settings"].update(checks=[], post_code=False)
    if enabled is not None:
        cfg["settings"]["incident_replay"] = enabled
    cfg["gate"]["mode"] = "off"
    case.cfg["phases"]["review"]["settings"].update(roles=["correctness"], clean_runs_required=1)
    prompts = []

    def runner(**kw):
        prompts.append(kw["prompt"])
        if "Ты отдельный агент Verify" in kw["prompt"]:
            assert not kw["writable"] and not kw.get("session_id")
            assert "Нет привязанной обработки" in kw["prompt"]
            return dict(text="No original sample available.", status="ok")
        return case.run_model(**kw)

    case.engine.runner = runner
    rid = case.start(init_git=True, allow_empty_commit=True)
    case.wait(rid, "done", timeout=60)
    seq = calls(case, rid)
    assert seq.count("incident_replay") == int(bool(enabled))
    entry = next(r for r in state(case, rid)["results"] if r["phase"] == "verify")
    evidence = entry["result"]["evidence"]
    assert ("incident_replay" in evidence) == bool(enabled)
    if enabled:
        assert seq.index("incident_replay") < seq.index("verify_analysis") < seq.index("review")
        assert evidence["incident_replay"]["report"] == "No original sample available."
        assert any(ref["artifact"] == "incident-replay.md" for ref in verify_evidence.references(evidence))
        for marker in ("Verify · анализ результатов", "Review the current story changes"):
            assert any(marker in prompt and "No original sample available." in prompt for prompt in prompts)


def test_flag_is_strictly_boolean():
    cfg = config.factory_preset("fast")
    cfg["phases"]["verify"]["settings"]["incident_replay"] = "false"
    with pytest.raises(ValueError, match="incident_replay"):
        config.normalise_config(cfg)


def test_replay_does_not_share_raw_values_or_substitute_failed_side(monkeypatch):
    def offline(root, rev, directory, python, payload):
        assert json.loads(payload)["text"] == "private"
        if rev == "broken":
            raise ValueError("private")
        return dict(fields={"a": "private", "b": None if rev == "base" else 7}, missing=[])
    monkeypatch.setattr(ocr_replay, "_run", offline)
    for tree in ("changed", "broken"):
        result = ocr_replay.compare(None, dict(head="base", tree=tree), ".", "python",
                                    dict(text="private", profile="rtk3"), lambda: None)
        assert "private" not in json.dumps(result)
        if tree == "changed":
            assert result["fields"] == {"a": "unchanged", "b": "filled"}
        else:
            assert "fields" not in result and "unavailable" in result["after"]


def test_replay_requires_ocr_permissions(monkeypatch):
    ctx = SimpleNamespace(phase="verify", state={"ocr_refs":["x"], "phases":["enrich","verify"]},
                          task={"ocr_run_id":"x"}, config=config.factory_preset("fast"))
    ctx.config["phases"]["enrich"]["settings"]["ocr_agent"] = True
    cfg = ctx.config["phases"]["verify"]
    cfg.update(model="pi/test", model_options={"executor":{"disabled_tools":["get_document"]}})
    assert "отключён" in ocr_replay.measure(ctx)["unavailable"]


def test_decisions_are_not_assigned_by_position_or_to_a_changed_request():
    kw = dict(request_type="decisions", decisions_state={"fields":{"x":1}}, decisions_questions={"v":{}})
    pair = dict(call=3, model="model", service="llm_gateway", response_available=True,
                request={"state":{"fields":{"x":1}}, "questions":{"v":{}}}, response={"answers":{}})
    assert ocr_replay_runner.Archive([pair, dict(pair, call=4)]).gateway(**kw) is None
    archive = ocr_replay_runner.Archive([pair])
    assert archive.gateway(**dict(kw, decisions_state={"fields":{"x":2}})) is None
    assert archive.gateway(**kw).parsed == pair["response"]
    assert archive.gateway(**kw) is None

def test_replay_measures_immutable_trees_and_does_not_log_values(tmp_path):
    import subprocess
    import sys

    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], text=True).strip()

    git("init", "-q")
    pkg = tmp_path / "parser/src/ocr_platform"
    for folder in ("services", "orchestration"):
        (pkg / folder).mkdir(parents=True)
        (pkg / folder / "__init__.py").write_text("")
    (pkg / "__init__.py").write_text("")
    (pkg / "orchestration/router.py").write_text('def load_profile(p): return {"fields":{"sample":{}}}')
    for name in ("field_review", "rtk3_regex_jev"):
        (pkg / "services" / (name + ".py")).write_text("")
    (pkg / "services/validation_service.py").write_text(
        "def profile_field_issues(*args): return []\ndef review_requirement(*args): return False, None"
    )
    module = pkg / "services/document_intel_service.py"
    template = """import socket
async def simple_extract_fields(text, *args):
    print(text)
    with socket.socket() as s:
        try:
            s.connect(('127.0.0.1',1))
        except PermissionError:
            pass
        else:
            raise RuntimeError('network')
    return {'sample':{'value':PLACEHOLDER}}
"""
    revisions = []
    for value in ("None", "text"):
        module.write_text(template.replace("PLACEHOLDER", value))
        git("add", "parser")
        revisions.append(git("write-tree"))
    module.write_text("raise RuntimeError('workspace version')")
    data = ocr_replay.compare(tmp_path, dict(zip(("head","tree"), revisions)), "parser",
                              sys.executable, {"text":"private-case", "calls":[], "profile":"rtk3"}, lambda:None)
    assert data["fields"] == {"sample":"filled"}
    assert "private-case" not in json.dumps(data)
    assert not data["paired"]
