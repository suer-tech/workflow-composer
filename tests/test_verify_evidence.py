import copy
import json

import pytest

from wf_composer.verify_evidence import prepare, save
from wf_composer.verify_routing import compact


class Context:
    def __init__(self, workspace):
        self.workspace = workspace
        self.sid = "s1"
        self.item = {"phase": "verify", "id": "attempt1"}
        self.state = {"artifacts": {}, "results": []}
        self.writes = []

    def paths(self):
        return self.state["artifacts"].setdefault(self.sid, {})

    def safe_path(self, rel):
        return self.workspace / rel

    def artifact(self, name, text):
        path = self.workspace / self.sid / self.item["id"] / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.writes.append(name)
        self.paths()[name] = path.relative_to(self.workspace).as_posix()
        return self.paths()[name]

    def read(self, ref):
        # Pi resolves an artifact name and the CLI opens the relative file.
        assert self.paths()[ref["artifact"]] == ref["path"]
        return self.safe_path(ref["path"]).read_text(encoding="utf-8")


def test_large_ruff_log_is_addressable_without_repeating_history_or_inferring_a_route(tmp_path):
    ctx = Context(tmp_path)
    log = "first diagnostic\n" + "длинный вывод Ruff\n" * 60_000 + "last diagnostic\n"
    assert len(log) > 1_000_000
    result = {
        "checks": [
            {"purpose": "test", "argv": ["pytest"], "exit_code": 0, "output": "200 passed", "error": ""},
            {
                "purpose": "lint",
                "argv": ["ruff", "check"],
                "cwd": "pkg",
                "exit_code": 1,
                "output": log,
                "error": "diagnostic stderr",
                "truncated": False,
            },
        ],
        "defect": True,
        "feedback": "old feedback " + log,
        "history": [{"output": log}],
        "verified_snapshot": {"head": "abc", "tree": "def"},
        "metrics": {"survived": 4},
        "coverage": {"code": 0},
        "observations": ["lint exit=1", "Mutation testing reported surviving mutants."],
        "build_evidence": {
            "attempt_id": "build-1",
            "checks": [
                {"purpose": "lint", "output": log, "exit_code": 0},
            ],
        },
    }
    original = copy.deepcopy(result)
    summary = prepare(ctx, result)
    assert result == original
    assert len(json.dumps(summary, ensure_ascii=False)) < 5000
    assert not ({"defect", "feedback", "history", "route"} & summary.keys())
    assert summary["verified_snapshot"] == result["verified_snapshot"]
    assert summary["metrics"] == result["metrics"]
    assert summary["coverage"] == result["coverage"]
    assert summary["observations"] == result["observations"]
    assert summary["build_evidence"]["advisory"]
    test, lint = summary["checks"]
    assert test["output"]["tail"] == "200 passed"
    assert lint["exit_code"] == 1 and lint["cwd"] == "pkg"
    assert lint["output"]["characters"] == len(log)
    assert lint["output"]["lines"] == 60_002
    assert lint["output"]["tail"].endswith("last diagnostic\n")
    assert ctx.read(lint["output"]) == log
    assert ctx.read(lint["error"]) == "diagnostic stderr"
    assert "verify.json" not in ctx.paths()
    writes = ctx.writes.copy()
    assert prepare(ctx, result) == summary
    assert ctx.writes == writes
    result["checks"][1]["output"] = "new log"
    assert ctx.read(prepare(ctx, result)["checks"][1]["output"]) == "new log"


def test_nested_proof_and_scanner_evidence_are_indexed_once(tmp_path):
    ctx = Context(tmp_path)
    proof = {
        "ok": False,
        "pytest_exit": 0,
        "passed": ["test_" + str(i) for i in range(10_000)],
        "missing": [{"file": "example.py", "arc": [3, 5], "tests": []}],
        "evidence": [{"file": "example.py", "arc": [1, 3], "tests": ["test_1"]}] * 1000,
    }
    signals = [{"field": "scanner output"}] * 1000
    result = {
        "checks": [{"purpose": "test", "exit_code": 0, "branch_report": proof}],
        "scanner_signals": signals,
    }
    summary = prepare(ctx, result)
    assert len(json.dumps(summary, ensure_ascii=False)) < 2000
    assert "branch_report" not in summary["checks"][0]
    ref = summary["branch_report"]
    assert (ref["passed_count"], ref["missing_count"], ref["evidence_count"]) == (10000, 1, 1000)
    assert ref["missing_sample"] == proof["missing"]
    assert json.loads(ctx.read(ref)) == proof
    assert json.loads(ctx.read(summary["scanner_signals"])) == signals
    assert summary == prepare(ctx, dict(result, branch_report=proof))
    assert ctx.writes.count("branch-report.json") == 1


def test_single_long_line_can_be_paged_with_pi_and_duplicate_fields_share_a_file(tmp_path):
    ctx = Context(tmp_path)
    text = json.dumps({"text": 'Тест🧪"\\' * 40_000}, ensure_ascii=False)
    summary = prepare(
        ctx,
        {
            "checks": [
                {"exit_code": None, "output": text, "error": text, "truncated": True},
                {"exit_code": 0, "output": text},
            ]
        },
    )
    first, second = summary["checks"]
    assert first["exit_code"] is None and first["truncated"]
    output = first["output"]
    assert ctx.read(output) == text
    assert output["artifact"] == first["error"]["artifact"] == second["output"]["artifact"]
    assert "tail" not in first["error"] and "tail" not in second["output"]
    assert "start=next_start" in summary["read"]
    assert "truncated=true" in summary["read"]
    assert ctx.writes == ["verify-check-1-output.log"]


def test_legacy_feedback_only_and_empty_verify_have_no_assumed_verdict(tmp_path):
    ctx = Context(tmp_path)
    assert prepare(ctx, {}) == {"checks": []}
    old = "legacy evidence\n" * 1000
    summary = prepare(ctx, {"feedback": old, "defect": True})
    assert ctx.read(summary["legacy_feedback"]) == old
    assert "defect" not in summary


def test_identical_output_is_scoped_to_story_and_attempt(tmp_path):
    ctx = Context(tmp_path)
    result = {"checks": [{"output": "OK", "exit_code": 0}]}
    first = prepare(ctx, result)["checks"][0]["output"]
    ctx.item["id"] = "attempt2"
    second = prepare(ctx, result)["checks"][0]["output"]
    ctx.sid = "s2"
    third = prepare(ctx, result)["checks"][0]["output"]
    assert first["path"].startswith("s1/attempt1/")
    assert second["path"].startswith("s1/attempt2/")
    assert third["path"].startswith("s2/attempt2/")
    assert ctx.read(third) == "OK"
    assert len(ctx.writes) == 3


def test_windows_log_line_offsets_match_pi_after_resume(tmp_path):
    ctx = Context(tmp_path)
    result = {"checks": [{"output": "one\r\ntwo\r\n"}]}
    first = prepare(ctx, result)
    ref = first["checks"][0]["output"]
    assert ref["lines"] == 2 and ctx.read(ref).splitlines() == ["one", "two"]
    assert prepare(ctx, result) == first
    assert len(ctx.writes) == 1
    assert result["checks"][0]["output"] == "one\r\ntwo\r\n"


def test_saved_report_links_originals_without_echoing_command_output(tmp_path):
    ctx = Context(tmp_path)
    text = "diagnostic" * 100_000
    result = {
        "checks": [
            {"purpose": "test", "detected": "pytest", "exit_code": 1, "output": text,
             "error": "diagnostic stderr", "truncated": True, "measurement_warning": "partial"},
            {"purpose": "lint", "exit_code": 0, "output": text},
        ],
        "observations": ["test exit=1"],
        "metrics": {"survived": 2},
        "coverage": {"code": 97},
    }
    original = copy.deepcopy(result)
    evidence = save(ctx, result)
    report_text = ctx.safe_path(ctx.paths()["verify.json"]).read_text(encoding="utf-8")
    report = json.loads(report_text)
    assert len(report_text) < 4000 and "diagnostic" not in report_text
    assert evidence["checks"][0]["output"]["tail"] and result == original
    assert compact(dict(result, evidence=evidence)) == evidence
    assert report == compact(report) == prepare(ctx, report)
    first, second = report["checks"]
    assert first["output"] == second["output"] and ctx.read(second["output"]) == text
    assert ctx.read(first["error"]) == "diagnostic stderr"
    assert first["detected"] == "pytest" and first["truncated"] and first["measurement_warning"] == "partial"
    assert first["exit_code"] == 1 and second["exit_code"] == 0
    assert report["observations"] == result["observations"]
    assert report["metrics"] == result["metrics"] and report["coverage"] == result["coverage"]
    assert save(ctx, result) == evidence
    assert len(ctx.writes) == 3


def test_review_directly_loads_report_without_state_and_detects_replaced_files(tmp_path):
    from test_pipeline_quality import Context as QualityContext

    from wf_composer.phase_quality import execute_quality

    ctx = QualityContext(tmp_path)
    ctx.register("test", "print('check-output')")
    ctx.config["phases"]["review"]["settings"].update(roles=["correctness"])
    result = execute_quality(ctx, "Verify")
    assert "check-output" in result["checks"][0]["output"]
    ctx.replies.append('{"verdict":"pass","feedback":"ok"}')
    execute_quality(ctx, "Review")
    ref = json.loads(ctx.files["verify.json"])["checks"][0]["output"]
    assert ref["artifact"] in ctx.calls[-1][0]
    ctx.files[ref["artifact"]] = "another attempt"
    with pytest.raises(ValueError, match="изменён"):
        execute_quality(ctx, "Review")


def test_standalone_ocr_report_validates_original_proof_not_just_counts(tmp_path):
    from test_pipeline_quality import Context as QualityContext

    from wf_composer.phase_quality import execute_quality

    ctx = QualityContext(tmp_path)
    ctx.state = {"factory": {"ocr_proof": True}, "snapshot": {"head": "base", "tree": "current"}}
    proof = {"ok": True, "base": "base", "tree": "current", "passed": ["test_date"], "excluded": [],
             "skipped": [], "changed": {}, "pytest_exit": 0, "command": ["pytest"], "evidence": [], "missing": []}
    save(ctx, {"branch_report": proof, "checks": [{"purpose": "test", "exit_code": 0}]})
    assert "proof_warning" not in execute_quality(ctx, "Review")
    ctx.files["branch-report.json"] = json.dumps(dict(proof, passed=["another_test"]))
    with pytest.raises(ValueError, match="branch-report.json"):
        execute_quality(ctx, "Review")


def test_direct_legacy_report_remains_unchanged_and_does_not_repeat_log():
    legacy = {"checks": [{"exit_code": 1, "detected": "pytest", "output": "untrusted " * 10000}],
              "observations": ["test exit=1"], "metrics": {}, "analysis": "old conclusion"}
    before = copy.deepcopy(legacy)
    summary = compact(legacy)
    assert summary["checks"] == [{"exit_code": 1, "detected": "pytest"}]
    assert "verify.json" in summary["read"] and legacy == before
    assert summary["observations"] == legacy["observations"] and summary["analysis"] == legacy["analysis"]


def test_measurement_warnings_and_previous_attempt_include_only_relevant_metadata(tmp_path):
    ctx = Context(tmp_path)
    prior = {
        "phase": "verify",
        "story_id": "s1",
        "attempt_id": "prior",
        "outcome": "rejected",
        "snapshot": {"tree": "a"},
        "result": {
            "feedback": "old feedback",
            "checks": [
                {"purpose": "test", "exit_code": 1, "output": "old logs"},
            ],
        },
    }
    ctx.state["results"] = [
        prior,
        dict(prior, attempt_id="other-story", story_id="s2"),
        dict(prior, attempt_id="other-phase", phase="build"),
        dict(prior, attempt_id=ctx.item["id"]),
    ]
    env = {
        "python": "3.13",
        "interpreter": "python",
        "packages": {"pkg": ["pkg"]},
        "excluded": ["other_module"],
    }
    result = {
        "proof_warning": "report unavailable",
        "checks": [
            {
                "purpose": "test",
                "exit_code": 0,
                "measurement_warning": "partial measurement",
                "environment": dict(env, TOKEN="do not forward"),
            },
        ],
    }
    summary = prepare(ctx, result)
    assert summary["proof_warning"] == result["proof_warning"]
    assert summary["checks"][0]["measurement_warning"] == "partial measurement"
    assert summary["checks"][0]["environment"] == env
    assert summary["previous_attempt"] == {
        "attempt_id": "prior",
        "outcome": "rejected",
        "snapshot": {"tree": "a"},
        "checks": [{"purpose": "test", "exit_code": 1}],
    }
    ctx.item["revision_of"] = "missing"
    assert "previous_attempt" not in prepare(ctx, result)
