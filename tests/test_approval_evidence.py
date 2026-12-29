import json
from copy import deepcopy
from types import SimpleNamespace

from wf_composer.approval_evidence import aliases, compact
from wf_composer.attempts import current_outputs


def test_approval_preserves_decisions_and_links_measurements_across_stories():
    log = "untrusted diagnostic " * 50_000
    raw = {"purpose": "test", "exit_code": 1, "output": log, "error": log}
    evidence = {"checks": [{"purpose": "test", "exit_code": 1, "output": {"tail": log[-400:]},
                            "measurement_warning": "Measurement unavailable"}],
                "branch_report": {"ok": True, "missing_count": 0, "artifact": "branch-report.json"},
                "scanner_signals": {"count": 2, "artifact": "verify-signals.json"},
                "coverage": {"code": 92}, "verified_snapshot": {"tree": "current"},
                "proof_warning": "Version mismatch"}
    decision = {"route": "review", "reason": "Known unrelated test failure", "destination": "Review disabled"}
    result = {"decision": decision, "analysis": decision["reason"], "evidence": evidence,
              "checks": [raw], "feedback": log, "branch_report": {"data": log},
              "scanner_signals": [log], "build_evidence": {"checks": [raw]}}
    rows = [
        {"phase": "build", "story_id": "S1", "result": {"build_checks": [dict(raw, output_tail=log)]}},
        {"phase": "verify", "story_id": "S1", "attempt_id": "first", "outcome": "rejected", "result": result},
        {"phase": "verify", "story_id": "S1", "attempt_id": "revised", "outcome": "accepted", "result": result},
        {"phase": "verify", "story_id": "S2", "attempt_id": "other", "outcome": "accepted",
         "result": {"checks": [raw], "analysis": "Legacy report", "metrics": {"crap": 4}}},
        {"phase": "review", "story_id": "S1", "result": {"verdict": "pass"}},
    ]
    paths = {"": {"verify-revised.json": "shared/other.json"},
             "S1": {"verify.json": "first/verify.json", "verify-decision.json": "revised/verify-decision.json"},
             "S2": {"verify.json": "other/verify.json", "plan.md": "other/plan.md"}}
    ctx = SimpleNamespace(phase="approve", sid=None, state={"results": rows, "artifacts": paths})
    details = {"stories": ["S1", "S2"], "reasons": ["security"], "results": current_outputs(ctx.state)}
    before = deepcopy((ctx.state, details))
    prompt = compact(ctx, details)
    assert (ctx.state, details) == before
    assert "untrusted diagnostic" not in json.dumps(prompt)
    assert json.dumps(prompt).count(decision["reason"]) == 1
    assert prompt["reasons"] == details["reasons"]
    build, revised, legacy, review = [row["result"] for row in prompt["results"]]
    assert build["build_checks"] == legacy["checks"] == [{"purpose": "test", "exit_code": 1}]
    assert revised["checks"] == [dict(legacy["checks"][0], measurement_warning="Measurement unavailable")]
    assert revised["proof_warning"] == evidence["proof_warning"]
    assert revised["decision"] == decision
    assert revised["coverage"] == evidence["coverage"]
    assert revised["verified_snapshot"] == evidence["verified_snapshot"]
    assert revised["scanner_signal_count"] == 2
    assert revised["branch_report"] == {"ok": True, "missing_count": 0}
    assert legacy["analysis"] == "Legacy report" and legacy["metrics"] == {"crap": 4}
    assert review == {"verdict": "pass"}
    names = aliases(ctx)
    assert len(names) == 3 and not names.keys() & paths[""].keys()
    revised_alias = prompt["results"][1]["deliverables"]["verify-decision.json"]["artifact"]
    assert names[revised_alias] == paths["S1"]["verify-decision.json"]
    assert revised_alias not in paths[""]
    for sid, report in (("S1", revised), ("S2", legacy)):
        ref = report["measurements"]
        assert names[ref["artifact"]] == ref["path"] == paths[sid]["verify.json"]


def test_approval_never_exposes_unfinished_or_unrelated_reports():
    rows = [{"phase": "verify", "story_id": sid, "result": {}, "outcome": status} for sid, status in (
        ("A", "accepted"), ("A", "rejected"), ("B", "pending"), ("C", "accepted"))]
    paths = {sid: {"verify.json": sid + "/verify.json"} for sid in ("A", "B", "unrelated")}
    ctx = SimpleNamespace(phase="approve", sid=None, state={"results": rows, "artifacts": paths})
    details = compact(ctx, {"results": current_outputs(ctx.state)})
    assert not aliases(ctx) and "read" not in details
    assert all("measurements" not in row["result"] for row in details["results"])
    paths["C"] = {"verify.json": "C/verify.json"}
    assert list(aliases(ctx).values()) == ["C/verify.json"]
    ctx.phase = "review"
    assert not aliases(ctx)
    ctx.phase, ctx.sid = "approve", "C"
    assert not aliases(ctx)


def test_approval_resolves_same_log_names_per_story_and_excludes_stale_files():
    rows = []
    log = "verify-check-1-output.log"
    paths = {"": {"verify-revised-" + log: "shared/unrelated"}}
    for sid, attempt in (("S1", "revised"), ("S2", "latest")):
        paths[sid] = {name: sid + "/initial/" + name for name in (
            "verify.json", log, "branch-report.json", "verify-signals.json",
            "verify-check-1-error.log", "verify-check-2-output.log", "private.md")}
        evidence = {
            "checks": [{"purpose": "test", "exit_code": 0, "detected": "unittest",
                        "output": {"artifact": log, "path": paths[sid][log], "tail": "log excerpt"},
                        "error": {"artifact": "verify-check-1-error.log", "path": "stale/log"}},
                       {"purpose": "lint", "exit_code": 1,
                        "output": {"artifact": "private.md", "path": paths[sid]["private.md"]}}],
            "branch_report": {"artifact": "branch-report.json", "path": paths[sid]["branch-report.json"]},
            "scanner_signals": {"artifact": "verify-signals.json",
                                "path": paths[sid]["verify-signals.json"], "count": 1},
        }
        rows.append({"phase": "verify", "attempt_id": attempt, "story_id": sid, "outcome": "accepted",
                     "result": {"evidence": evidence}})
    ctx = SimpleNamespace(phase="approve", sid=None, state={"results": rows, "artifacts": paths})
    prompt = compact(ctx, {"results": rows})
    assert "log excerpt" not in json.dumps(prompt)
    names = aliases(ctx)
    assert len(names) == 8 and not names.keys() & paths[""].keys()
    for row in prompt["results"]:
        sid = row["story_id"]
        refs = row["result"]["measurements"]["files"]
        assert row["result"]["checks"][0]["detected"] == "unittest"
        assert set(refs) == {log, "branch-report.json", "verify-signals.json"}
        for key, ref in refs.items():
            assert names[ref["artifact"]] == ref["path"] == paths[sid][key]


def test_hybrid_approval_sends_summary_to_judge_and_original_to_owner():
    from wf_composer.pipeline import Engine

    check = {"purpose": "test", "exit_code": 1, "output": "raw command log"}
    row = {"phase": "verify", "story_id": "S1", "attempt_id": "abc", "outcome": "accepted",
           "result": {"checks": [check], "decision": {"route": "review", "reason": "Independent failure"}}}
    state = {"phases": ["build", "verify", "approve"], "signals": [], "stories": [{"id": "S1"}],
             "results": [row], "artifacts": {"S1": {"verify.json": "abc/verify.json"}}}
    gate = {"mode": "hybrid", "reviewers": ["judge"], "reviewer_models": {}, "model": "fixture"}
    phase = {"settings": {"triggers": [], "condition": "always"}, "gate": gate}
    calls = []

    def call(prompt, **kwargs):
        assert kwargs["reviewer"] == "judge"
        assert "Independent failure" in prompt and "raw command log" not in prompt
        assert next(iter(aliases(ctx))) in prompt
        calls.append("judge")
        return '{"verdict":"pass","feedback":"Recommendation"}'

    def ask(kind, question, actions, details):
        assert details["results"] == [row]
        assert details["recommendations"][0]["feedback"] == "Recommendation"
        calls.append(kind)
        return {"action": "accept"}

    ctx = SimpleNamespace(phase="approve", sid=None, state=state, item={}, call=call, ask=ask,
                          config={"phases": {"approve": phase}})
    assert Engine.__new__(Engine)._approve(ctx) == []
    assert calls == ["judge", "approve"]
