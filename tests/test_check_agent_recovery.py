"""Offline advisory checks for executors, judges and CLI tool continuations."""
import json
import sys

import pytest

from test_artifact_revision import case
from test_build_checks import context
from wf_composer import build_checks, dependency_install, environment_setup, review_tools


PROPOSAL = dict(package="fixture-lib", source="worker/requirements.txt", reason="Missing dependency")
CHECK = dict(purpose="test", files=["test_task.py"])


@pytest.fixture
def advisory(tmp_path, monkeypatch):
    ctx = context(tmp_path)
    ctx.data = {}
    (tmp_path / "test_task.py").write_text("def test_task(): pass")
    (tmp_path / "test_other.py").write_text("def test_other(): pass")
    calls = []

    def command(ctx, item, purpose):
        executable = "isolated" if ctx.state.get("check_choices") else "initial"
        return ".", tmp_path, [executable, *item["argv"][1:]], None

    def execute(root, argv, timeout):
        calls.append(("check", argv))
        code = 0 if argv[0] == "isolated" else 1
        message = "first line\n" + "x" * 8000 + "\ntoken=hidden\nlast line"
        return dict(exit_code=code, output=message, error="", truncated=False)

    def prepare(ctx, item, run):
        calls.append(("prepare", item["purpose"]))
        if item["language"] == "javascript":
            return None
        row = build_checks.inspect(tmp_path, ctx.config, ctx.commands)[0]
        ctx.state["check_choices"] = {".": {"signature":"prepared", "source":row, "runner":None}}
        return ctx.state["check_choices"]["."]

    def install(ctx, item, choice, proposal, run):
        calls.append(("install", proposal))
        if item["language"] == "javascript":
            assert choice is None
        else:
            assert choice["signature"] == "prepared"
        return dict(status="installed", package=proposal["package"], output="ok")

    monkeypatch.setattr(build_checks, "_check_command", command)
    monkeypatch.setattr(build_checks, "_run", execute)
    monkeypatch.setattr(environment_setup, "ensure_choice", prepare)
    monkeypatch.setattr(dependency_install, "install_dependency", install)
    return ctx, calls


@pytest.mark.parametrize("phase", ["executor", *review_tools.QUALITY])
def test_recovery_reuses_scope_in_every_check_role(advisory, phase):
    ctx, calls = advisory
    check = build_checks.run_check
    if phase != "executor":
        ctx.phase = phase
        check = build_checks.reviewer_check
    events = []
    repair = dict(CHECK, install_dependency=PROPOSAL)
    assert check(ctx, repair)["status"] == "unavailable"
    assert calls == []
    failed = check(ctx, CHECK)
    assert failed["status"] == "failed" and not failed["truncated"]
    assert "first line" in failed["output"] and "last line" in failed["output"]
    assert "hidden" not in failed["output"]
    assert check(ctx, dict(repair, files=["test_other.py"]))["status"] == "unavailable"
    assert check(ctx, dict(repair, install_dependency=dict(PROPOSAL, argv=["arbitrary"])))["status"] == "unavailable"
    assert len(calls) == 1
    passed = check(ctx, repair, emit=lambda kind, payload: events.append((kind, payload)))
    assert passed["status"] == "passed" and passed["installation"]["status"] == "installed"
    assert [action for action, _ in calls] == ["check", "prepare", "install", "check"]
    assert calls[0][1][1:] == calls[-1][1][1:] == ["-m", "pytest", "test_task.py"]
    assert calls[-1][1][0] == "isolated"
    assert [e["status"] for kind, e in events if kind == "agent_message"] == [
        "installing", "installed", "retrying", "passed"]
    assert all(e["tool"] == "install_dependency" and e["attempt"] == 1 for _, e in events)
    assert check(ctx, repair)["status"] == "unavailable"
    assert len(calls) == 4


def test_no_bypass_by_repeating_failed_check_or_changing_project(advisory, monkeypatch):
    ctx, calls = advisory
    monkeypatch.setattr(environment_setup, "ensure_choice", lambda *args: {})
    monkeypatch.setattr(dependency_install, "install_dependency",
                        lambda *args: dict(status="blocked", package="", output="Cannot install"))
    check = build_checks.run_check
    repair = dict(CHECK, install_dependency=PROPOSAL)
    for left in (2, 1):
        assert check(ctx, CHECK)["recovery_attempts_left"] == left
        assert check(ctx, dict(repair, project="unrelated"))["status"] == "unavailable"
        assert check(ctx, repair)["installation"]["status"] == "blocked"
    assert check(ctx, CHECK)["recovery_attempts_left"] == 0
    assert "exhausted" in check(ctx, repair)["error"]
    assert [k for k, _ in calls] == ["check"] * 3


def test_npm_lint_retries_original_command_with_lockfile(advisory, monkeypatch):
    ctx, calls = advisory
    item = dict(language="javascript", purpose="lint", argv=["npm", "run", "lint"])
    monkeypatch.setattr(build_checks, "discover", lambda *a, **k: [item])
    assert build_checks.run_check(ctx, {"purpose":"lint"})["status"] == "failed"
    repair = dict(purpose="lint", install_dependency=dict(PROPOSAL, source="package-lock.json"))
    result = build_checks.run_check(ctx, repair)
    assert result["status"] == "failed" and result["recovery_attempts_left"] == 1
    assert [k for k, _ in calls] == ["check", "prepare", "install", "check"]
    assert calls[0][1] == calls[-1][1]


def test_build_cli_executor_receives_check_result_without_skipping_verify(case):
    case.enable("build", "verify")
    case.cfg["phases"]["verify"]["settings"].update(checks=["test"], post_code=False)
    command = [sys.executable, "-c", "print('independent-check')"]
    prompts = []
    def run(**kwargs):
        if kwargs["writable"]:
            prompts.append(str(kwargs["prompt"]))
            if len(prompts) == 1:
                return dict(text=json.dumps(dict(run_check=dict(purpose="test"))),
                            status="ok", session_id="cli-writer")
            assert kwargs["session_id"] == "cli-writer"
            kwargs["prompt"] = prompts[0] + "\n" + prompts[1]
        return case.run_model(**kwargs)
    case.engine.runner = run
    rid = case.start(init_git=True, allow_empty_commit=True,
                     commands=[dict(language="python",purpose="test",argv=command)])
    case.wait(rid,"done")
    assert len(prompts) == 2 and "install_dependency" in prompts[0] and "independent-check" in prompts[1]
    checks = [e for e in case.engine.events(rid) if e["kind"]=="agent_message" and "check" in e["payload"]]
    assert checks[0]["payload"]["check"]["status"]=="passed" and checks[0]["payload"]["call_id"]
