"""Inject faults only in disposable Git projects. Model replies are scripted."""
from contextlib import closing
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from test_acceptance_flow import git
from test_factory import local, setup_factory_repository
from test_factory_reliability import finished
from wf_composer import projects
from wf_composer.config import REVIEW_ROLES, factory_preset
from wf_composer.engine_storage import load_run
from wf_composer.pipeline import Engine, cycle, item


PLAN_ERROR = "Missing the zero boundary"
REVIEW_ERROR = "double(0) incorrectly returns -1"
FINAL = "def double(x):\n    return 2 * x\n"
WRONG = "def double(x):\n    return x\n"
PARTIAL = "def double(x):\n    return 2 * x if x else -1\n"


def launch(local, *, corrections=2, test_fault=None):
    app, pid = local
    setup_factory_repository(app, pid)
    root = Path(projects.get_project(app.store, pid)["path"])
    git(root, "config", "user.name", "Factory Fixture")
    git(root, "config", "user.email", "fixture@example.invalid")
    (root / "tests").mkdir()
    (root / "tests/test_double.py").write_text(
        "import unittest\nfrom value import double\n"
        "class Double(unittest.TestCase):\n"
        "    def test_double(self): self.assertEqual(double(3), 6)\n"
    )
    git(root, "add", "tests")
    git(root, "commit", "-m", "test: require double of positive input")
    cfg = factory_preset("fast")
    phases = cfg["phases"]
    for name, phase in phases.items():
        phase["enabled"] = name in ("plan", "build", "verify", "review", "approve")
        phase["gate"]["mode"] = "off"
    phases["plan"]["gate"].update(mode="agent", reviewers=["judge"], max_retries=1)
    phases["plan"]["enabled"] = not test_fault
    phases["test_first"]["enabled"] = bool(test_fault)
    phases["test_first"]["settings"]["cfg"] = False
    phases["build"]["settings"]["max_corrections"] = corrections
    phases["verify"]["settings"].update(language="python", checks=["test"], post_code=False)
    phases["review"]["settings"].update(clean_runs_required=2, adaptive_rounds=False)
    if test_fault == "verify":
        phases["review"]["settings"].update(roles=list(REVIEW_ROLES), adversarial=True)
    elif test_fault == "review":
        phases["review"]["settings"]["roles"] = ["test_completeness"]
    phases["approve"]["settings"]["condition"] = "always"
    cfg["completion"].update(auto_commit=True, report=True)
    app.settings.save_project_workflow(pid, cfg)
    app.factory.save(pid, dict(options=dict(notifications=True, mode="launch", branch="main",
                                            sequence=True, automation="auto", integrate=False)))
    app.factory.control(pid, dict(action="start"))
    builds = []
    reviews = []

    def runner(*, workspace, prompt, writable=False, **kwargs):
        source = Path(workspace) / "value.py"
        if "Подготовка окружения. Ты исполнитель" in prompt:
            assert not writable and "collect" in prompt
            answer = dict(action="ready",reason="Fixtures collected.")
        elif "Planning engine:" in prompt:
            answer = "Double positive values" if PLAN_ERROR not in prompt else "Double positive values and zero"
        elif "Assess this phase output" in prompt:
            complete = "positive values and zero" in prompt
            answer = dict(verdict="pass" if complete else "reject", feedback="" if complete else PLAN_ERROR)
        elif "Write runnable tests" in prompt:
            assert writable
            test = Path(workspace) / "tests/test_double.py"
            weak = "self.assertIsNotNone(double(0))"
            if weak in test.read_text():
                assert "Vacuous zero assertion" in prompt
                test.write_text(test.read_text().replace(weak, "self.assertEqual(double(0), 0)"))
            else:
                test.write_text(test.read_text() + f"    def test_zero(self): {weak}\n")
            answer = "Covered zero"
        elif "Implement this story in the worktree" in prompt:
            assert writable
            source.write_text(FINAL if test_fault else [WRONG, PARTIAL, FINAL][len(builds)])
            builds.append(prompt)
            answer = dict(status="implemented", summary="Implemented double")
        elif "Classify changes" in prompt:
            answer = dict(core_changed=False, contract_changed=False)
        elif "Verify · анализ результатов" in prompt:
            assert not writable
            if test_fault == "verify" and "assertIsNotNone" in (Path(workspace) / "tests/test_double.py").read_text():
                answer = dict(route="test_first", reason="Vacuous zero assertion")
            elif source.read_text() == WRONG:
                answer = dict(route="build", reason="double(3) returned 3 instead of 6")
            else:
                answer = dict(route="review", reason="Current checks cover the change")
        elif "Review · анализ заключений" in prompt:
            assert not writable
            if test_fault and "assertEqual(double(0), 0)" not in (Path(workspace) / "tests/test_double.py").read_text():
                answer = dict(route="test_first", reason="Vacuous zero assertion")
            elif source.read_text()==FINAL:
                answer = dict(route="approve", reason="Both zero and positive inputs now pass after the earlier partial fix")
            else:
                answer = dict(route="build", reason=REVIEW_ERROR)
        elif "Review the current story changes" in prompt:
            assert not writable and "Verification evidence:" in prompt
            reviews.append(source.read_text())
            if test_fault:
                complete = "assertEqual(double(0), 0)" in (Path(workspace) / "tests/test_double.py").read_text()
                answer = dict(verdict="pass" if complete else "reject", kind="tests",
                              feedback="" if complete else "Vacuous zero assertion")
            else:
                complete = reviews[-1] == FINAL
                answer = dict(verdict="pass" if complete else "reject", feedback="" if complete else REVIEW_ERROR)
        elif "Challenge these findings" in prompt:
            assert not writable and "Verification evidence:" in prompt
            answer = dict(verdict="pass", feedback="Confirmed")
        elif "Write one Conventional" in prompt:
            answer = "fix: double input including zero"
        else:
            raise AssertionError(prompt[:150])
        if isinstance(answer,dict) and "Отклонённые попытки · " in prompt:
            attempts,_ = json.JSONDecoder().raw_decode(prompt.split("Отклонённые попытки · ")[-1])
            answer["reviewed_attempts"]=[item["id"] for item in attempts]
        return dict(text=answer if isinstance(answer, str) else json.dumps(answer),
                    status="ok", session_id=kwargs.get("session_id") or str(uuid4()))

    app.engine.runner = runner
    app.factory.notify(pid, "Implement double for positive integers and zero.")
    task, = app.factory.board(pid)["tasks"]
    return root, task["run_id"], builds, reviews


def test_auto_commit_requires_repaired_plan_new_checks_and_clean_reviews(local):
    app, _ = local
    root, rid, builds, reviews = launch(local)
    result = finished(app, rid)
    assert result["status"] == "done", result.get("decision")
    assert len(builds) == 3 and "positive values and zero" in builds[0]
    assert "double(3) returned 3 instead of 6" in builds[1] and REVIEW_ERROR in builds[2]
    assert reviews == [PARTIAL, FINAL, FINAL]
    findings = result["findings"]
    assert [f["phase"] for f in findings] == ["plan", "verify", "review"]
    for f in findings:
        assert [step["status"] for step in f["history"]] == ["open", "fixed", "confirmed"]
    with closing(app.store.connect()) as db:
        _, state = load_run(db, rid)
    checks = [e for e in state["results"] if e["phase"] == "verify"]
    assert [e["result"]["checks"][0]["exit_code"] for e in checks] == [1, 0, 0]
    assert len({e["snapshot"]["tree"] for e in checks}) == 3
    assert checks[-1]["snapshot"] == state["verified_snapshot"] == state["snapshot"]
    kinds = [e["kind"] for e in app.engine.events(rid)]
    assert "waiting" not in kinds and kinds.count("auto_approved") == 1
    assert kinds.index("auto_approved") > max(i for i, k in enumerate(kinds) if k == "finding_changed")
    commit = result["delivery"]["commit"]
    assert commit and not result["delivery"]["merged"]
    assert git(root, "show", f"{commit}:value.py") == FINAL.strip()
    assert git(root, "rev-parse", commit + "^") == git(root, "rev-parse", "main")
    assert not (root / "value.py").exists() and not git(root, "remote")


def test_exhausted_corrections_blocks_auto_commit_until_explicit_extension(local):
    app, _ = local
    root, rid, builds, reviews = launch(local, corrections=1)
    result = finished(app, rid)
    decision = result["decision"]
    assert result["status"] == "waiting" and decision["kind"] == "correction_limit"
    assert reviews == [PARTIAL] and len(builds) == 2
    assert result["findings"][-1]["status"] == "open"
    assert not result["delivery"] and "accept" not in decision["actions"]
    assert git(result["workspace"], "rev-parse", "HEAD") == git(root, "rev-parse", "main")
    app.engine.decide(rid, decision["decision_id"], decision["revision"], "extend", {"attempts": 1})
    result = finished(app, rid)
    assert result["status"] == "done", result.get("decision")
    assert len(builds) == 3 and reviews == [PARTIAL, FINAL, FINAL]
    assert [f["status"] for f in result["findings"]] == ["confirmed"] * 3
    assert git(root, "show", result["delivery"]["commit"] + ":value.py") == FINAL.strip()


def test_weak_assertion_routes_to_test_first_without_rebuilding_correct_code(local):
    app, _ = local
    root, rid, builds, reviews = launch(local, test_fault="review")
    result = finished(app, rid)
    assert result["status"] == "done", result.get("decision")
    assert len(builds) == 1 and reviews == [FINAL, FINAL, FINAL]
    finding, = result["findings"]
    assert finding["target"] == "tests"
    assert [e["phase"] for e in finding["history"]] == ["review", "test_first", "review"]
    assert finding["status"] == "confirmed"
    with closing(app.store.connect()) as db:
        _, state = load_run(db, rid)
    checks = [e for e in state["results"] if e["phase"] == "verify"]
    assert len(checks) == 2 and checks[0]["snapshot"] != checks[1]["snapshot"]
    assert checks[-1]["snapshot"] == state["verified_snapshot"] == state["snapshot"]
    commit = result["delivery"]["commit"]
    test = git(root, "show", f"{commit}:tests/test_double.py")
    assert "assertEqual(double(0), 0)" in test and "assertIsNotNone" not in test


def test_verify_repair_runs_only_configured_review_rounds(local):
    app, _ = local
    root, rid, builds, reviews = launch(local, test_fault="verify")
    result = finished(app, rid)
    assert result["status"] == "done", result.get("decision")
    with closing(app.store.connect()) as db:
        _, state = load_run(db, rid)
    assert [r["phase"] for r in state["results"]] == [
        "test_first", "build", "verify", "test_first", "verify", "review", "review"]
    assert len(builds) == 1 and len(reviews) == 2 * len(REVIEW_ROLES)
    for row in state["results"][-2:]:
        assert row["snapshot"] == state["verified_snapshot"]
        assert [j["role"] for j in row["result"]["judgments"]] == [*REVIEW_ROLES, "adversarial"]
    assert list(state["clean"].values()) == [2]
    assert git(root, "show", result["delivery"]["commit"] + ":value.py") == FINAL.strip()


@pytest.mark.parametrize("route", ["test_first", "verify", "environment"])
def test_verify_retry_keeps_pending_review_and_later_stories(route):
    phases = ["test_first", "build", "verify", "review", "approve"]
    fail = item("verify", "A", route_recorded=True)
    tail = [item("review", "A"), *cycle(phases, "B"), item("approve"), item("complete")]
    state = dict(phases=phases, queue=[fail, *tail], clean={"A": 1, "B": 1}, results=[])
    ctx = SimpleNamespace(phase="verify", item=fail, state=state, story=None, sid="A",
                          check_workspace=lambda: None)
    retry = Engine._apply_quality(None, ctx, dict(decision=dict(route=route, reason="gap")))
    assert [x["phase"] for x in retry] == (["test_first", "verify"] if route == "test_first" else ["verify"])
    assert retry[-1]["recheck"] and all(x["story_id"] == "A" for x in retry)
    assert "environment_retry" not in retry[-1]  # Older stored routes never restore the removed agent.
    assert state["queue"][1:] == tail and state["clean"] == {"A": 0, "B": 1}
