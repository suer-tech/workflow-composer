"""Regression cases for the two comparison runs, with no external model traffic."""
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest

from test_artifact_revision import case, calls
from test_measurement_recovery import prepare
from test_session_documents import journal
from test_ui_graph import graph_browser
from wf_composer import projects
from wf_composer.attempts import traceability
from wf_composer.config import factory_preset
from wf_composer.model_context import launch_roles
from wf_composer.phase_quality import _prepare_tool
from wf_composer.pi_runner import PiRunner


def test_launch_roles_resolve_actual_reviewer_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path/"config.toml").write_text('model="cli-model"\nmodel_reasoning_effort="high"\n')
    cfg = factory_preset("fast")
    review = cfg["phases"]["review"]
    review["settings"]["adversarial"] = True
    review["gate"].update(mode="agent", reviewer_models={"adversarial": "pi/fixture/test"})
    review["model_options"] = {"reviewer:adversarial": {"thinking": "low"}, "gate:judge":{"thinking":"minimal"}}
    rows = [r for r in launch_roles(cfg, SimpleNamespace()) if r["phase"] == "review"]
    assert [(r["role"], r["runtime"], r["model"], r["thinking"]) for r in rows] == [
        ("executor", "Codex CLI", "cli-model", "high"),
        ("correctness", "Codex CLI", "cli-model", "high"),
        ("adversarial", "Pi", "pi/fixture/test", "low"),
        ("judge", "Codex CLI", "cli-model", "minimal")]


def test_requirement_ids_are_not_decisions():
    state = dict(hierarchical=True, stories=[dict(id="S1",description="R001–R003, D12, T1")])
    assert "| R001–R003 | D12" in traceability(state)[-2]


def test_no_panel_for_settled_task(case):
    case.enable("enrich")
    case.cfg["phases"]["enrich"]["settings"].update(depth="adaptive", respondent="ai_panel")
    case.engine.runner = lambda **kw: dict(status="ok", text="[]")
    rid = case.start()
    case.wait(rid, "done")
    assert calls(case, rid) == ["briefing"]
    assert any(e["kind"] == "brief_skipped" for e in case.engine.events(rid))


@pytest.mark.parametrize("concurrent", [False, True])
def test_save_only_verified_replacement(case, concurrent):
    rid, waiting = prepare(case)
    other = [sys.executable, "-c", "print(42)"]
    if concurrent:
        projects.set_command(case.store, case.project["id"], "python", "mutation", other)
    case.decide(rid, waiting, "compare_mutations", {"save_after_success": True})
    case.wait(rid, "done")
    argv = projects.list_commands(case.store, case.project["id"])[0]["argv"]
    if concurrent:
        assert argv == other
    else:
        assert argv[-1].endswith("comparison_mutation.py")


def test_preparation_reports_start_and_failure(tmp_path):
    events = []
    ctx = SimpleNamespace(engine=True, checkpoint=lambda k, p: events.append((k, p)))
    _prepare_tool(ctx, tmp_path, [sys.executable, "-c", "exit(1)"], "Ruff")
    assert [k for k, _ in events] == ["tool_preparation"] * 2
    assert "duration" not in events[0][1] and events[1][1]["duration"] >= 0
    assert "ошибка" in events[1][1]["text"]


@pytest.mark.parametrize("risk,adaptive,sensitive,expected", [
    (True, True, False, 2), (False, False, False, 2), (False, True, False, 1),
    (False, True, True, 2), (False, True, None, 2),
])
def test_review_count_uses_checked_git_change(case, risk, adaptive, sensitive, expected):
    root = Path(case.project["path"])
    for args in (["init"], ["config","user.name","Test"], ["config","user.email","test@example.org"]):
        subprocess.run(["git",*args],cwd=root,check=True)
    (root/"threshold.py").write_text("def below(a,b): return a > b\n")
    subprocess.run(["git","add","threshold.py"],cwd=root,check=True)
    subprocess.run(["git","commit","-m","fixture"],cwd=root,check=True)
    case.enable("build","verify","review")
    case.cfg["phases"]["review"]["settings"].update(adaptive_rounds=adaptive, clean_runs_required=2)
    case.cfg["phases"]["verify"]["settings"].update(checks=["test"])
    def run(**kwargs):
        if kwargs["writable"]:
            (Path(kwargs["workspace"])/"threshold.py").write_text("def below(a,b): return a < b\n")
            return dict(text="fixed", status="ok")
        if "Review the current story changes" in kwargs["prompt"] and adaptive:
            assert "one_round_sufficient" in kwargs["prompt"]
            return dict(text=json.dumps(dict(verdict="pass", feedback="Fully covered", one_round_sufficient=True)), status="ok")
        if "Classify changes" in kwargs["prompt"]:
            assert "sensitive_change" in kwargs["prompt"]
            classification = dict(core_changed=risk, contract_changed=False)
            if sensitive is not None:
                classification["sensitive_change"] = sensitive
            return dict(text=json.dumps(classification), status="ok")
        return case.run_model(**kwargs)
    case.engine.runner = run
    rid = case.start(commands=[dict(language="python",purpose="test",argv=[sys.executable,"-B","-c",
                           "from threshold import below; assert below(1,2) and not below(2,2)"])])
    case.wait(rid,"done")
    assert calls(case,rid).count("review") == expected


@pytest.mark.parametrize("continue_story", [False, True])
def test_pi_verify_reuses_documents_but_command_is_isolated(case, tmp_path, monkeypatch, continue_story):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    runner = PiRunner(tmp_path)
    runner.catalog = {"fixture":["demo"]}
    runner.default_model = "pi/fixture/demo"
    case.engine.runner = runner
    case.enable("plan","build","verify")
    case.cfg["phases"]["verify"]["settings"].update(post_code=True, checks=["mutation"])
    if continue_story:
        case.cfg["phases"]["verify"]["model_options"]={"executor":{"session":"continue"}}
    plan = "Approved requirement. " * 80
    received = []
    def invoke(body, on_event):
        received.append(body)
        prompt = body["prompt"]
        if "Propose the argv" in prompt:
            return dict(status="ok", text=json.dumps({"argv":[sys.executable, "-c", "print(1)"]}))
        result = case.run_model(**body)
        if "Planning engine" in prompt:
            result["text"] = plan
        if "Write runnable tests" in prompt:
            (Path(body["workspace"])/"test_case.py").write_text("def test_case(): assert True")
        sid = body.get("session_id")
        if not sid:
            sid = f"date_{uuid4()}.jsonl"
            journal(runner.home,body["workspace"],sid,prompt,True)
        else:
            path = runner.home/"sessions"/sid
            parent = json.loads(path.read_text().splitlines()[-1])["id"]
            with path.open("a", encoding="utf8") as file:
                file.write(json.dumps(dict(type="message",parentId=parent,id=str(uuid4()),
                                           message=dict(role="user",content=prompt)))+"\n")
        result.update(session_id=sid,pi=dict(usage=[dict(input_tokens=500,output_tokens=25)],context_window=64000))
        return result
    monkeypatch.setattr(runner, "_invoke", invoke)
    rid = case.start(init_git=True,allow_empty_commit=True)
    case.wait(rid,"waiting","register_mutation")
    tests, command = received[-2:]
    assert "Write runnable tests" in tests["prompt"]
    assert bool(tests["session_id"]) == continue_story
    assert (plan.strip() not in tests["prompt"]) == continue_story
    assert ("SHA-256" in tests["prompt"]) == continue_story
    assert command["session_id"] is None and not command["artifacts"] and not command["liveDiff"]
    assert "executables_on_path" in command["prompt"]
    case.engine.request_control(rid, "stop")


def test_mixed_launch_dialog(graph_browser):
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    cfg = factory_preset("fast")
    review = cfg["phases"]["review"]
    review["settings"]["adversarial"] = True
    model = "pi/fixture/opponent"
    app.pi.catalog = {"fixture":["opponent"]}
    app.pi.parameters = {model: {"levels":["medium"]}}
    review["gate"]["reviewer_models"] = {"adversarial":model}
    app.settings.save_workflow(tid, cfg)
    page.reload()
    page.get_by_role("button", name="Запустить задачу").click()
    dialog = page.get_by_role("dialog", name="Запуск задачи")
    expect(dialog.get_by_text("В этом запуске используются разные адаптеры.")).to_be_visible()
    for text in ("Review · Correctness", "Codex CLI", "Review · Adversarial", model, "medium", "1 или 2"):
        expect(dialog).to_contain_text(text)
