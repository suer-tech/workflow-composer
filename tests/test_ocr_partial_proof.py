"""Verify keeps exact positive witnesses even when pytest reports other failures."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from wf_composer import approval_evidence, ocr_proof, ocr_proof_runner, verify_evidence


@pytest.fixture
def checked(tmp_path, monkeypatch):
    folder = tmp_path / "module"
    (folder / "src").mkdir(parents=True)
    (folder / "src/fixture.py").write_text("def f(x):\n    if x:\n        return 1\n    return 0\n")
    monkeypatch.setattr(ocr_proof, "changed_lines", lambda *_: {"src/fixture.py": [2]})
    snapshot = {"head": "base", "tree": "tree"}
    ctx = SimpleNamespace(workspace=tmp_path, state={"snapshot": snapshot})
    return ctx, folder


def _check(checked, script, *flags):
    pytest.importorskip("coverage")
    ctx, folder = checked
    (folder / "test_fixture.py").write_text("import pytest\nfrom fixture import f\n" + script)

    def run(root, command, timeout):
        process = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=timeout, check=False)
        return {"exit_code": process.returncode, "output": process.stdout, "error": process.stderr}

    return ocr_proof.execute(ctx, folder, [sys.executable, "-m", "pytest", "-q", *flags], run, 45)


def test_partial_results_reach_verify_and_approve_without_losing_real_failures(checked):
    ctx, _ = checked
    result = _check(checked, """
def test_pass(): assert f(1) == 1
def test_fail(): assert f(0) == 123, "Traceback (most recent call last)"
def test_skip(): pytest.skip()
@pytest.fixture
def broken():
    yield
    assert False
def test_bad_teardown(broken): assert f(0) == 0
""")
    assert result["exit_code"] == 1 and "Traceback (most recent call last)" in result["output"]
    proof = result["branch_report"]
    assert proof["status"] == "partial" and proof["pytest_exit"] == 1 and not proof["ok"]
    assert proof["failed"] == ["test_fixture.py::test_bad_teardown", "test_fixture.py::test_fail"]
    assert proof["skipped"] == ["test_fixture.py::test_skip"] and not proof["not_run"]
    assert proof["passed"] == ["test_fixture.py::test_pass"]
    assert {tuple(row["arc"]): row["tests"] for row in proof["evidence"]} == {
        (2, 3): proof["passed"], (2, 4): []}
    assert proof["missing"] == [{"file": "src/fixture.py", "arc": [2, 4], "tests": []}]
    with pytest.raises(ValueError, match="Частичные.*упали 2.*1 из 2") as exc:
        ocr_proof.validate(proof, ctx.state["snapshot"])
    artifacts = {}
    ctx.artifact = artifacts.__setitem__
    evidence = verify_evidence.save(ctx, {"checks": [result], "proof_warning": str(exc.value)})
    assert json.loads(artifacts["branch-report.json"]) == proof
    assert "evidence" not in evidence["branch_report"] and "decision" not in evidence
    assert evidence["branch_report"]["failed_sample"] == proof["failed"]
    summary = approval_evidence.compact(SimpleNamespace(phase="approve", sid=None, state={}),
        {"results": [{"phase": "verify", "result": {"evidence": evidence}}]})["results"][0]["result"]
    branch = summary["branch_report"]
    assert (branch["passed_count"], branch["failed_count"], branch["skipped_count"]) == (1, 2, 1)
    assert (branch["confirmed_count"], branch["evidence_count"], branch["missing_count"]) == (1, 2, 1)
    assert branch["status"] == "partial" and summary["proof_warning"] == str(exc.value)


def test_complete_branch_coverage_does_not_hide_unrelated_failure_or_unrun_tests(checked):
    result = _check(checked, """
def test_pass(): assert f(1) == 1 and f(0) == 0
def test_other(): assert False
def test_not_run(): assert True
""", "-x")
    proof = result["branch_report"]
    assert result["exit_code"] == 1 and not proof["ok"] and not proof["missing"]
    assert proof["status"] == "partial" and proof["not_run"] == ["test_fixture.py::test_not_run"]
    with pytest.raises(ValueError, match="не запущены 1.*2 из 2"):
        ocr_proof.validate(proof, checked[0].state["snapshot"])


def test_failed_tests_never_prove_branches(checked):
    result = _check(checked, "def test_fail(): assert f(1) == 2\n")
    proof = result["branch_report"]
    assert not proof["ok"] and proof["status"] == "unconfirmed"
    assert len(proof["missing"]) == 2 and not proof["passed"]
    with pytest.raises(ValueError, match="Нет пройденных.*0 из 2"):
        ocr_proof.validate(proof, checked[0].state["snapshot"])


def test_identical_partial_results_can_be_routed_to_review_or_build_by_verify(checked, monkeypatch):
    from wf_composer import phase_quality, verify_routing

    ctx, _ = checked
    result = _check(checked, "def test_yes(): assert f(1) == 1\ndef test_no(): assert f(0) == 2\n")
    ctx.state.update(factory={"ocr_proof": True}, results=[], phases=["build", "verify", "review"])
    ctx.config = {"phases": {"verify": {"gate": {"mode": "agent"},
                  "settings": {"post_code": False, "language": "python", "checks": ["test"]}}}}
    ctx.item = {"phase": "verify", "id": "attempt"}
    ctx.sid = "s1"
    ctx.check_workspace = lambda: None
    ctx.task = {}
    artifacts = {}
    ctx.artifact = artifacts.__setitem__
    monkeypatch.setattr(phase_quality, "_execute_check", lambda *_: [dict(result, purpose="test")])
    measured = phase_quality.execute_quality(ctx, "Verify")
    assert measured["checks"][0]["exit_code"] == 1
    assert "branch_report" not in measured["checks"][0] and measured["branch_report"] == result["branch_report"]
    assert "test exit=1" in measured["observations"] and "decision" not in measured
    assert "Частичные" in measured["proof_warning"] and measured["proof_warning"] in artifacts["verify.json"]
    for route in ("review", "build"):
        def decide(prompt, *, stage, chosen=route):
            assert stage == "verify_analysis"
            assert all(key in prompt for key in ("test_fixture.py::test_no", "1 из 2", "branch-report.json"))
            return json.dumps({"route": chosen, "reason": "Assessment for this example"})

        ctx.call = decide
        decision = verify_routing.analyze(ctx, measured)
        assert decision["decision"]["route"] == route
        assert decision["evidence"]["branch_report"]["status"] == "partial"


@pytest.mark.parametrize("exit_code", [1, 2, 3, 4, 5, None])
def test_runner_problem_without_report_retains_diagnostic_and_exit_status(checked, exit_code):
    ctx, folder = checked
    original = {"exit_code": exit_code, "output": "trace", "error": "diagnostic"}
    result = ocr_proof.execute(ctx, folder, ["python", "-m", "pytest"], lambda *_: original.copy(), 1)
    assert all(result[k] == v for k, v in original.items())
    assert result["measurement_warning"] and "branch_report" not in result


def test_report_from_a_different_process_outcome_is_not_accepted(checked):
    def run(root, command, timeout):
        path = Path(command[3])
        report = json.loads(path.with_suffix(".input").read_text("utf8"))
        path.write_text(json.dumps({**report, "pytest_exit": 0, "ok": True}))
        return {"exit_code": 1, "output": "failed", "error": ""}

    ctx, folder = checked
    result = ocr_proof.execute(ctx, folder, ["python", "-m", "pytest"], run, 1)
    assert "branch_report" not in result and result["measurement_warning"] and result["exit_code"] == 1


def test_thousands_of_tests_use_one_bulk_query_without_inferring_arcs_from_lines(monkeypatch):
    coverage = pytest.importorskip("coverage")
    data = coverage.CoverageData(no_disk=True)
    tests = {f"test.py::test_variant[{i}]" for i in range(4100)}
    for test in tests:
        data.set_context(test)
        data.add_arcs({"parser.py": [(2, 3), (3, 4)]})
    data.set_context("failed")
    data.add_arcs({"parser.py": [(2, 4)]})
    monkeypatch.setattr(data, "set_query_context", lambda *_: pytest.fail("one query per test"))
    found = ocr_proof_runner._witnesses(data, "parser.py", [(2, 3), (2, 4)], tests)
    assert found == {(2, 3): sorted(tests), (2, 4): []}


def test_public_coverage_fallback_checks_arcs_and_resets_query_context():
    pytest.importorskip("coverage")
    names = []
    data = SimpleNamespace(set_query_context=names.append, set_query_contexts=names.append,
                           arcs=lambda file: [(2, 3), (3, 4)])
    found = ocr_proof_runner._witnesses(data, "parser.py", [(2, 3), (2, 4)], {"pass"})
    assert found == {(2, 3): ["pass"], (2, 4): []}
    assert names == ["pass", None]
