import pytest
import test_ocr_gate as fixtures
import test_transition_context as transitions

from wf_composer import causal_analysis as causes
from wf_composer.transition_preview import preview

local = fixtures.local
case = transitions.case


@pytest.mark.parametrize("mode", ["single", "independent"])
def test_ocr_analysis_and_review(local, monkeypatch, mode):
    pair = mode == "independent"
    replies = (["independent-evidence"] if pair else []) + [
        fixtures.diagnosis("confirmed"),
        fixtures.PASS,
        "primary-evidence",
        "merged-diagnosis",
        fixtures.PASS,
    ]
    app, rid, calls, reads = fixtures.launch(
        local, monkeypatch, replies, cause_analysis=mode
    )
    state = fixtures.finished(app, rid)
    stages = fixtures.stages(app, rid)
    assert state["status"] == "done", state.get("decision")
    assert stages == (["independent"] if pair else []) + [
        "ocr_agent",
        "ocr_gate",
        "research",
        "cause_analysis",
        "gate",
    ]
    assert len(reads) == 1
    for call in calls:
        assert call["prompt"].count("менее 10%") == 1
        assert "ручную сверку" in call["prompt"]
        assert "редкой рабочей гипотезой" in call["prompt"]
        assert "долю k/n" in call["prompt"]
    for i in [0, 1] if pair else [0]:
        assert "проверь повторяемость через find_similar" in calls[i]["prompt"]
        assert "mode=list, signal=all" in calls[i]["prompt"]
        assert "15 минут" in calls[i]["prompt"]
        assert "гипотезу о серийном сбое" in calls[i]["prompt"]
        assert calls[i]["prompt"].count(causes.FLOW) == 1
        assert calls[i]["prompt"].count(causes.SOURCE) == 1
    gate = calls[stages.index("ocr_gate")]["prompt"]
    assert "Независимо сверь период, числитель и знаменатель" in gate
    assert "Частота сама по себе не определяет маршрут" in gate
    assert "оценку серийного сбоя" in calls[stages.index("research")]["prompt"]
    if pair:
        assert not calls[0]["session_id"] and not calls[1]["session_id"]
        assert "story_read" not in calls[0]["prompt"]
        assert "independent-evidence" not in calls[1]["prompt"]
        assert "independent-evidence" in calls[-2]["prompt"]
        assert "на каком шаге расходятся их схемы" in calls[-2]["prompt"]
    assert "primary-evidence" in calls[-2]["prompt"]
    assert causes.FLOW in calls[-2]["prompt"]
    assert causes.SCOPE in calls[-1]["prompt"]
    assert (
        "merged-diagnosis" in calls[-1]["prompt"] and "первичны" in calls[-1]["prompt"]
    )
    assert all(not c["writable"] for c in calls)
    names = {
        e["payload"]["name"] for e in app.engine.events(rid) if e["kind"] == "artifact"
    }
    assert {"research.md", "context_pack.md"} <= names
    assert ("independent.md" in names) == pair


def test_blind_preview_and_analysis(case):
    case.enable("enrich")
    phase = case.cfg["phases"]["enrich"]
    phase["settings"].update(briefing=False, cause_analysis="independent")
    params = {
        "config": case.cfg,
        "source": "enrich",
        "target": "enrich",
        "scenario": "incoming",
    }
    blind = preview(case.app, case.task, dict(params, step="independent"))
    assert blind["parameters"][
        "session"
    ] == "fresh" and "story_read" not in transitions.text(blind)
    assert "самостоятельное заключение" in transitions.text(blind)
    analysis = transitions.text(
        preview(case.app, case.task, dict(params, step="cause_analysis"))
    )
    assert "Сопоставь оба заключения" in analysis
    assert "Основное исследование" in analysis and "Независимое заключение" in analysis
    phase["settings"]["cause_analysis"] = "off"
    assert preview(case.app, case.task, dict(params, step="independent"))["inactive"]


def test_old_profiles_keep_optional_analytics_off_and_inputs_unchanged(case):
    from wf_composer.config import normalise_config

    case.enable("enrich")
    settings = case.cfg["phases"]["enrich"]["settings"]
    settings.update(briefing=False, code_research=False)
    assert (
        "cause_analysis"
        not in normalise_config(case.cfg)["phases"]["enrich"]["settings"]
    )
    case.wait(case.start(), "done")
    assert case.calls == []
    settings["cause_analysis"] = "unknown"
    with pytest.raises(ValueError):
        normalise_config(case.cfg)


def test_plan_distinguishes_proposals_even_when_architect_is_skipped(case):
    from wf_composer.causal_analysis import PLAN

    case.enable("enrich", "plan")
    request = preview(
        case.app, case.task, {"config": case.cfg, "source": "enrich", "target": "plan"}
    )
    assert transitions.text(request).count(PLAN) == 1


def test_architect_compares_the_source_and_the_consumer(case):
    case.enable("enrich", "architect", "plan")
    request = preview(
        case.app,
        case.task,
        {"config": case.cfg, "source": "enrich", "target": "architect"},
    )
    assert causes.DESIGN in transitions.text(request)
    assert causes.PLAN not in transitions.text(request)
    assert "менее 10%" in transitions.text(request)
    assert "редкой рабочей гипотезой" not in transitions.text(request)


def test_history_guidance_respects_disabled_reads():
    from wf_composer.ocr_tools import HISTORY_GUIDE
    from wf_composer.phase_content import ocr_request

    phase = {"model_options": {"executor": {"disabled_tools": ["find_similar"]}}}
    request = ocr_request({"ocr_prompt": "Check the alert"}, "{}", phase)
    assert HISTORY_GUIDE not in request
    assert "find_similar" not in request
    assert "При недоступной истории явно укажи пробел" in request


@pytest.mark.parametrize(
    "phase",
    [
        "enrich",
        "architect",
        "plan",
        "test_first",
        "build",
        "verify",
        "review",
        "approve",
    ],
)
@pytest.mark.parametrize("reviewer", [None, "judge"])
def test_evidence_standard_reaches_both_sides_of_each_ocr_decision(
    case, phase, reviewer
):
    from wf_composer.model_context import compose

    role = "reviewer" if reviewer else "executor"
    task = {"prompt": "One alert", "ocr_run_id": "origin"}
    request, _ = compose(
        case.cfg, {}, phase, task, None, {}, "Evaluate", role=role, reviewer=reviewer
    )
    assert request.count("менее 10%") == 1
    assert "Ровно 10%" in request and "редкой рабочей гипотезой" in request
    assert (
        "ручную сверку" in request and "сами по себе не создают требований" in request
    )
    assert "Неизвестная частота не равна нулю" in request
    assert "долю k/n" in request and "проверь реальную историю" in request


@pytest.mark.parametrize("phase,stage", [
    ("enrich", "knowledge"), ("enrich", "briefing"), ("enrich", "independent"),
    ("enrich", "route"), ("plan", "decomposition"), ("build", "classification"),
    ("build", "environment_setup"), ("test_first", "test_recovery"),
    ("verify", "update_map"), ("verify", "verify_scope"), ("verify", "command"),
    ("review", "review_analysis"), ("complete", None),
])
def test_evidence_standard_for_auxiliary_assignments(case, phase, stage):
    from wf_composer.model_context import Prompt, compose, part
    request, _ = compose(case.cfg, {}, phase, {"prompt": "A task"}, None, {},
                         Prompt([part("Assignment", phase, "Read")]), stage=stage)
    assert request.count("менее 10%") == 1 and "долю k/n" in request
    assert "Не дублируй" in request and "редкой рабочей гипотезой" not in request


def test_direct_intake_and_hierarchy_prompts_follow_the_same_rule():
    from wf_composer.factory import monitor_layers
    from wf_composer.phase_content import proposal_prompt
    opts = dict(instructions="Monitor", location="Here", limit=1, source="ocr")
    layers = monitor_layers(opts, [], [])
    for prompt in (" ".join(text for _, text in layers), proposal_prompt({"prompt": "Test"})):
        assert prompt.count("менее 10%") == 1 and "долю k/n" in prompt
    assert "ручную сверку" in dict(layers)["Основания решения"]
