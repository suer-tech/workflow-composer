"""Exercise finding lifecycles in the real worker without any external services."""
import json
from pathlib import Path
from types import SimpleNamespace
import pytest

from test_artifact_revision import case, calls
from test_factory import local
from test_factory_reliability import finished
from test_factory_route import proposal
from test_ocr_gate import diagnosis, launch, PASS, REJECT, stages
from test_scope_review import scripted
from wf_composer import findings
from wf_composer.pipeline import Engine

LINE = "- Optional cache extension"
DOC = "# Context\n- Required outcome\n" + LINE + "\n"
REMOVE = dict(PASS, findings=True, finding_kind="substantive", feedback="Delete optional extension",
              scope_only=True, scope=[dict(text=LINE, decision="drop", reason="Not in the task")])
EXPECTED = ["open", "fixed", "confirmed"]


def history(row):
    return [entry["status"] for entry in row["history"]]


@pytest.mark.parametrize("legacy", [False, True])
def test_deleted_note_no_longer_blocks_judge_route(local, monkeypatch, legacy):
    change = REMOVE.copy()
    if legacy:
        change.pop("scope_only")
    seq = [diagnosis(), PASS, DOC, change, *([PASS] if legacy else []),
           proposal("model_error", "no_defect"), dict(PASS, route="model_error", route_decision="accept")]
    app, rid, turns, _ = launch(local, monkeypatch, seq, research=True, downstream=("plan",), route_decider="agent")
    result = finished(app, rid)
    assert result["status"] == "done", result.get("decision")
    assert result["delivery"]["status"] == "observe" and result["routing"]["decided_by"] == "agent"
    assert stages(app, rid).count("scope_check") == int(legacy)
    assert len(turns) == 6 + int(legacy)
    if legacy:
        assert LINE in turns[4]["prompt"] and change["feedback"] in turns[4]["prompt"]
    for turn in turns[-2:]:
        prompt = turn["prompt"]
        assert LINE not in prompt
        assert "- Required outcome" in prompt
        assert (PASS if legacy else change)["feedback"] in prompt
        assert "F001" in prompt
    row, = result["findings"]
    assert row["stage"] == "scope" and history(row) == EXPECTED
    assert row["id"] == "F001" and row["target"] == LINE
    assert [e["payload"]["status"] for e in app.engine.events(rid) if e["kind"] == "finding_changed"] == EXPECTED
    outputs = {a["name"]:Path(result["workspace"])/a["path"] for a in result["artifacts"]}
    assert LINE not in outputs["context_pack.md"].read_text("utf8")
    assert "F001" in outputs["summary_report.md"].read_text("utf8")
    edit, = json.loads(outputs["scope-decisions.json"].read_text("utf8"))["items"]
    assert edit["finding_id"] == "F001" and edit["text"] == LINE and edit["resolved"] == "drop"


def test_scope_does_not_clear_unrelated_substantive_finding(local, monkeypatch):
    mixed = dict(REMOVE, issues=["Unresolved contract conflict"], scope_only=False)
    clarified = dict(REJECT, feedback="Fix the contract first", issues=mixed["issues"])
    seq = [diagnosis(), PASS, DOC, mixed, clarified, "Amended contract\n"+LINE, REMOVE,
           proposal("model_error", "no_defect"),
           dict(PASS, route="model_error", route_decision="accept")]
    app, rid, turns, _ = launch(local, monkeypatch, seq, research=True, downstream=("plan",), route_decider="agent")
    result = finished(app, rid)
    assert "Уточни свой вердикт" in turns[4]["prompt"] and LINE in turns[4]["prompt"]
    assert "revision" in stages(app,rid) and "Unresolved contract conflict" in turns[5]["prompt"]
    assert [(r["stage"],r["status"]) for r in result["findings"]] == [("gate","confirmed"),("scope","confirmed")]
    assert result["findings"][0]["history"][0]["attempt"] != result["findings"][1]["history"][0]["attempt"]
    assert result["status"] == "done"
    assert result["routing"]["proof_source"] == "diagnosis"


def test_scope_recheck_gets_one_clarification_from_same_judge(case):
    case.enable("plan")
    case.cfg["phases"]["plan"]["gate"].update(mode="agent", reviewers=["judge"])
    legacy = {key: value for key, value in REMOVE.items() if key != "scope_only"}
    unclear = dict(PASS, findings=True, finding_kind="substantive", feedback="Check alignment")
    scripted(case, [DOC, legacy, unclear, PASS])
    rid = case.start()
    result = case.wait(rid, "done")
    assert calls(case, rid) == ["plan", "gate", "scope_check", "scope_check"]
    assert "Check alignment" in case.calls[-1]["prompt"]
    assert "Проверь только оставшиеся замечания" in case.calls[-1]["prompt"]
    assert history(result["findings"][0]) == EXPECTED


def test_second_contradiction_pauses_and_retries_only_the_clarification(case):
    case.enable("plan")
    case.cfg["phases"]["plan"]["gate"].update(
        mode="agent", reviewers=["judge"], reviewer_models={"judge": "judge-test-model"})
    mixed = dict(PASS, findings=True, finding_kind="substantive", issues=["Missing requirement"])
    runner = scripted(case, [DOC, mixed, mixed, PASS])
    rid = case.start()
    waiting = case.wait(rid, "waiting", "operation_failed")
    assert "повторно указал pass" in waiting["decision"]["prompt"]
    assert calls(case, rid) == ["plan", "gate", "gate"]
    assert not waiting.get("findings")
    assert [turn["model"] for turn in case.calls[1:]] == ["judge-test-model"] * 2
    assert "Missing requirement" in case.calls[2]["prompt"] and LINE in case.calls[2]["prompt"]
    case.engine = Engine(case.store, runner=runner)
    case.decide(rid, waiting, "retry")
    case.wait(rid, "done")
    assert calls(case, rid) == ["plan", "gate", "gate", "gate"]
    assert "Уточни свой вердикт" in case.calls[3]["prompt"]


@pytest.mark.parametrize("kind,automatic,pause", [
    ("editorial", True, False), ("editorial", False, True),
    ("substantive", True, True), (None, True, True),
])
def test_only_explicit_editorial_advice_allows_automatic_hierarchy(local, kind, automatic, pause):
    from wf_composer.config import factory_preset

    app, pid = local
    config = factory_preset("fast")
    for key, phase in config["phases"].items():
        phase["enabled"] = key == "plan"
    plan = config["phases"]["plan"]
    plan["settings"].update(auto_slice=True, decomposition_mode="auto")
    plan["gate"].update(mode="agent", reviewers=["judge"])
    app.settings.save_project_workflow(pid, config)
    app.factory.save(pid, {"options": {"notifications": True, "mode": "launch", "auto_slice": automatic}})
    app.factory.control(pid, {"action": "start"})
    story = {"id": "S1", "title": "Fix", "description": "Correct comparison"}
    epic = {"id": "E1", "title": "Test", "description": "Example", "stories": [story]}
    verdict = dict(PASS, findings=True, feedback="Shorten the title")
    if kind:
        verdict["finding_kind"] = kind
    scripted(SimpleNamespace(engine=app.engine, calls=[]), ["Plan", PASS, [epic], verdict])
    app.factory.notify(pid, "event")
    rid = app.factory.board(pid)["tasks"][0]["run_id"]
    result = finished(app, rid)
    if pause:
        decision = result["decision"]
        assert decision["kind"] == "hierarchy"
        assert verdict["feedback"] in decision["details"]["feedback"]
        app.engine.decide(rid, decision["decision_id"], decision["revision"], "accept")
        result = finished(app, rid)
    assert result["status"] == "done", result.get("decision")
    assert result["stories"][0]["id"] == "S1"
    assert result["findings"][0]["severity"] == (kind or "substantive")
    assert stages(app, rid) == ["plan", "gate", "decomposition", "scope_hierarchy"]


@pytest.mark.parametrize("phase", ["enrich", "architect", "plan"])
def test_grade_exact_markdown_removal_no_model_retry(case, phase):
    case.enable(phase)
    phase_cfg=case.cfg["phases"][phase]
    phase_cfg["gate"].update(mode="agent",reviewers=["judge"])
    if phase=="architect":
        phase_cfg["settings"]["mermaid"]=False
    if phase=="enrich":
        phase_cfg["settings"].update(briefing=False,code_research=True,scope_decider="agent")
    scripted(case, [DOC,REMOVE])
    result = case.wait(case.start(), "done")
    assert len(case.calls) == 2
    assert history(result["findings"][0]) == EXPECTED
    assert result["findings"][0]["phase"] == phase


def test_two_semantic_findings_revised_and_confirmed_on_next_attempt(case):
    case.enable("plan")
    case.cfg["phases"]["plan"]["gate"].update(mode="agent",reviewers=["judge"],max_retries=1)
    scripted(case, ["first",dict(REJECT,issues=["missing A","missing B"]), "corrected", PASS])
    rid=case.start()
    result=case.wait(rid,"done")
    assert calls(case,rid)==["plan","gate","revision","gate"]
    assert [r["text"] for r in result["findings"]]==["missing A","missing B"]
    assert all(history(r)==EXPECTED for r in result["findings"])
    assert "missing A" in case.calls[2]["prompt"] and "missing B" in case.calls[2]["prompt"]


def test_declined_judgment_requires_explicit_human_override_across_restart(case):
    case.enable("plan")
    case.cfg["phases"]["plan"]["gate"].update(mode="agent",reviewers=["judge"],max_retries=0)
    runner=scripted(case,["draft",REJECT])
    rid=case.start()
    waiting=case.wait(rid,"waiting","attempt_limit")
    assert waiting["findings"][0]["status"]=="open"
    case.engine=Engine(case.store,runner=runner)
    case.decide(rid,waiting,"accept")
    row,=case.wait(rid,"done")["findings"]
    assert history(row)==["open","waived"] and len(case.calls)==2


def test_diagnosis_recheck_is_distinct_from_final_gate(local,monkeypatch):
    seq=[diagnosis(),REJECT,diagnosis(),PASS,"context",PASS,
         proposal("model_error","no_defect"),dict(PASS,route="model_error",route_decision="accept")]
    app,rid,_,_=launch(local,monkeypatch,seq,research=True,downstream=("plan",),route_decider="agent")
    result=finished(app,rid)
    row,=result["findings"]
    assert row["stage"]=="ocr_gate" and history(row)==EXPECTED
    assert result["status"]=="done"


def test_story_recheck_cannot_confirm_other_story_reviewer_or_stale_snapshot():
    state=dict(phases=["build","verify","review"],snapshot={"tree":"new"},verified_snapshot={"tree":"old"})
    ctx=SimpleNamespace(state=state,item={"id":"one"},phase="review",sid="S1",checkpoint=lambda *a:None)
    findings.quality_failure(ctx,{"kind":"code","judgments":[dict(REJECT,role="correctness")]})
    row,=state["findings"]
    ctx.phase="build"
    ctx.sid="S2"
    findings.quality_pass(ctx,{})
    assert row["status"]=="open"
    ctx.sid="S1"
    findings.quality_pass(ctx,{})
    assert row["status"]=="fixed"
    ctx.phase="review"
    verdict={"judgments":[dict(PASS,role="correctness")]}
    findings.quality_pass(ctx,verdict)
    state["verified_snapshot"]=state["snapshot"]
    findings.quality_pass(ctx,{"judgments":[dict(PASS,role="security")]})
    assert row["status"]=="fixed"
    findings.quality_pass(ctx,verdict)
    assert history(row)==EXPECTED


def test_ocr_template_points_to_project_documentation():
    profile=json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_bytes())
    prompt=profile["prompts"]["enrich"]["executor"]
    assert all(label in prompt for label in ("от корня проекта", "OCR-document-parser/",
               "docs/wiki/JEV_REQUIRED_NULL.md",".agents/skills/ocr-testing/SKILL.md","только на чтение"))

def test_partial_review_confirms_only_matching_ids(case):
    case.enable("plan")
    case.cfg["phases"]["plan"]["gate"].update(mode="agent",reviewers=["judge"],max_retries=2)
    scripted(case, ["first",dict(REJECT,issues=["missing A","missing B"]),
                    "second",dict(REJECT,issues=["missing B"],resolved_ids=["F001","F999"]),
                    "third", PASS])
    result=case.wait(case.start(),"done")
    first,second=result["findings"]
    assert history(first)==EXPECTED
    assert history(second)==["open","fixed","open","fixed","confirmed"]
    assert "F001" in case.calls[3]["prompt"] and "F002" in case.calls[3]["prompt"]
    assert "F002" in case.calls[5]["prompt"] and "F001" not in case.calls[5]["prompt"]


def test_protected_scope_line_is_never_confirmed_by_absence(case):
    case.enable("plan")
    case.cfg["phases"]["plan"]["gate"].update(mode="agent", reviewers=["judge"])
    line = "- Implement the assigned stories."
    protected = dict(REMOVE, scope=[dict(text=line,decision="drop",reason="optional")])
    scripted(case, ["# Plan\n"+line,protected])
    state = case.wait(case.start(),"done")
    assert state["findings"][0]["status"]=="open"
    assert not any(v["stage"]=="scope" for v in state["findings"])
    plan = next(a for a in state["artifacts"] if a["name"]=="plan.md")
    assert line in (Path(state["workspace"])/plan["path"]).read_text("utf8")


@pytest.mark.parametrize("initial,final,expected", [
    ({"feedback": "Нет отчёта только в тексте ошибки. Исправь обработчик."}, None, None),
    ({"kind": "evidence"}, {"kind": "tests"}, "tests"),
    ({"kind": "environment"}, {"kind": "code"}, "code"),
])
def test_review_follows_final_verdict_instead_of_keywords_or_disputed_findings(initial, final, expected):
    from wf_composer.phase_quality import _review
    replies = iter([initial, final])

    def respond(*args, **kwargs):
        return json.dumps({**REJECT, **next(replies)})

    settings = dict(roles=["correctness"], adversarial=bool(final), thresholds={})
    config = {"phases": {"review": {"settings": settings, "gate": {"mode": "agent"}}}}
    ctx = SimpleNamespace(story={"title": "test"}, config=config, read=lambda _: "{}",
                          call=respond, artifact=lambda *a: None, phase="review", item={})
    result = _review(ctx)
    votes = result["judgments"]
    assert result["defect"] and "kind" not in result
    assert len(votes) == (2 if final else 1)
    assert votes[0].get("kind") == initial.get("kind")
    assert votes[-1]["role"] == ("adversarial" if final else "correctness")
    assert votes[-1].get("kind") == expected

    ctx.previous = {"result": result, "files": {"review.json": json.dumps(result)}}
    revised = dict(REJECT, kind="evidence", issues=["Show verification for the final tree"])
    ctx.call = lambda *a, **k: json.dumps(revised)
    result = _review(ctx)
    assert "kind" not in result and result["judgments"] == votes
    assert result["revision"]["kind"] == "evidence"
    assert revised["issues"][0] in result["feedback"]
