"""Verify analysis, optional judge and agent decisions in the shared task/factory UI."""
import json

from playwright.sync_api import expect

from test_ui_graph import close_phase, edit_phase, expand_step, graph_browser
from test_ui_journal import event, new_journal
from wf_composer.config import factory_preset


def test_enrich_independent_mode_and_context(graph_browser):
    page, app, _, tid = graph_browser
    phase = edit_phase(page, "enrich")
    phase.get_by_label("Анализ первопричины", exact=True).select_option("independent")
    close_phase(page, "enrich")
    cfg = app.workflow(tid)["phases"]["enrich"]["settings"]
    assert cfg["code_research"] and cfg["cause_analysis"] == "independent"
    expect(page.locator('.workflow-route [data-lane="enrich"] [data-step="cause_analysis"]')).to_have_count(1)
    phase = edit_phase(page, "enrich")
    page.locator(".phase-context-toggle").click()
    context = page.get_by_role("complementary", name="Контекст перехода")
    scenario = context.get_by_label("Сценарий перехода")
    scenario.select_option("independent")
    expect(context).to_contain_text("самостоятельное заключение")
    scenario.select_option("cause_analysis")
    expect(context).to_contain_text("Сопоставь оба заключения")
    expect(context.locator(".phase-output")).to_contain_text("independent.md")
    phase.get_by_label("Анализ первопричины", exact=True).select_option("off")
    close_phase(page, "enrich")
    expect(page.locator('.workflow-route [data-lane="enrich"] [data-step="cause_analysis"]')).to_have_count(0)


def test_incident_replay_is_a_manual_verify_step(graph_browser):
    page, app, _, tid = graph_browser
    phase = edit_phase(page, "verify")
    label = "Воспроизведение инцидента"
    check = phase.get_by_role("checkbox", name=label, exact=True)
    expect(check).not_to_be_checked()
    check.check()
    close_phase(page, "verify")
    assert app.workflow(tid)["phases"]["verify"]["settings"]["incident_replay"]
    lane = page.locator('.workflow-route [data-lane="verify"]')
    expect(lane.locator('[data-step="incident_replay"] + [data-step="verify_analysis"]')).to_have_count(1)
    lane.locator('[data-step="incident_replay"]').click()
    page.locator(".phase-context-toggle").click()
    panel = page.get_by_role("complementary", name="Контекст перехода")
    expect(panel.get_by_label("Сценарий перехода").locator("option:checked")).to_have_text(label)
    expect(panel).to_contain_text("Ты отдельный агент Verify")
    expect(panel.locator(".phase-output")).to_contain_text("incident-replay.md")
    page.get_by_role("checkbox", name=label, exact=True).uncheck()
    close_phase(page, "verify")
    expect(lane.locator('[data-step="incident_replay"]')).to_have_count(0)


def test_optional_map_is_first_in_verify_and_shown_in_context(graph_browser):
    page, app, _, tid = graph_browser
    phase = edit_phase(page, "verify")
    toggle = phase.get_by_role("checkbox", name="Обновление карты ветвлений", exact=True)
    expect(toggle).not_to_be_checked()
    toggle.check()
    close_phase(page, "verify")
    assert app.workflow(tid)["phases"]["verify"]["settings"]["update_map"]
    lane = page.locator('.workflow-route [data-lane="verify"]')
    expect(lane.locator(".workflow-steps > [data-step]").first).to_have_attribute("data-step","update_map")
    lane.locator('[data-step="update_map"]').click()
    page.locator(".phase-context-toggle").click()
    context = page.get_by_role("complementary", name="Контекст перехода")
    scenario = context.get_by_label("Сценарий перехода")
    expect(scenario.locator("option:checked")).to_have_text("Обновление карты ветвлений")
    expect(context).to_contain_text("До запуска проверок изучи diff Build")
    expect(context.locator(".phase-output")).to_contain_text("test_paths.md")
    scenario.select_option("map-review")
    expect(context).to_contain_text("Замечания Review")
    expect(context).to_contain_text("Карта ветвлений после сверки")
    scenario.select_option("verify_scope")
    expect(context).to_contain_text("Карта ветвлений после сверки")
    page.get_by_role("checkbox", name="Обновление карты ветвлений", exact=True).uncheck()
    close_phase(page, "verify")
    expect(lane.locator('[data-step="update_map"]')).to_have_count(0)


def test_verify_executor_and_judge_are_independent(graph_browser):
    page, app, _, tid = graph_browser
    phase = edit_phase(page, "verify")
    phase.get_by_label("Модель исполнителя").select_option("fixture-executor")
    judge = phase.locator('[data-step="reviewer:judge"]')
    judge.get_by_role("checkbox").check()
    judge.locator('[data-reviewer-model="judge"]').select_option("fixture-judge")
    page.locator(".phase-context-toggle").click()
    context = page.get_by_role("complementary", name="Контекст перехода")
    scenario = context.get_by_label("Сценарий перехода")
    expect(scenario.locator("option:checked")).to_have_text("Анализ результатов")
    expect(context.locator(".context-meta")).to_contain_text("fixture-executor")
    expect(context).to_contain_text("Доступные маршруты")
    expect(context).to_contain_text("verify-decision.json")
    expect(context).to_contain_text("verify-check-*.log")
    scenario.select_option("verify_scope")
    expect(context).to_contain_text("Карта зависимостей")
    expect(context).to_contain_text("Доступные проверки")
    expect(context).to_contain_text("reuse")
    expect(context).to_contain_text("attempt_id")
    expect(context.locator(".phase-output")).to_contain_text("check-scope.json")
    expect(context.locator(".context-meta")).to_contain_text("fixture-executor")
    scenario.select_option("gate")
    expect(context.locator(".context-meta")).to_contain_text("fixture-judge")
    close_phase(page, "verify")
    saved = app.workflow(tid)["phases"]["verify"]
    assert saved["model"] == "fixture-executor"
    assert saved["gate"]["reviewer_models"]["judge"] == "fixture-judge"
    lane = page.locator('.workflow-route [data-lane="verify"]')
    expect(lane.locator('[data-step="verify_analysis"] + [data-step="reviewer:judge"]')).to_have_text("Судья")
    phase = edit_phase(page, "verify")
    phase.locator('[data-step="reviewer:judge"]').get_by_role("checkbox").uncheck()
    close_phase(page, "verify")
    expect(lane.locator('[data-step="reviewer:judge"]')).to_have_count(0)
    expect(lane.locator('[data-step="verify_analysis"]')).to_be_visible()


def test_review_verdict_has_separate_model_and_preview(graph_browser):
    page, app, _, tid = graph_browser
    phase = edit_phase(page, "review")
    verdict = expand_step(phase, "verdict")
    verdict.get_by_label("Модель исполнителя").select_option("fixture-executor")
    page.locator(".phase-context-toggle").click()
    context = page.get_by_role("complementary", name="Контекст перехода")
    context.get_by_label("Сценарий перехода").select_option("review_analysis")
    expect(context.locator(".context-meta")).to_contain_text("fixture-executor")
    expect(context).to_contain_text("Доступные маршруты")
    expect(context.get_by_label("Получатель запроса")).to_be_hidden()
    close_phase(page, "review")
    assert app.workflow(tid)["phases"]["review"]["model"] == "fixture-executor"


def test_verify_map_marks_analysis_then_judge_and_scopes_decision_to_story(graph_browser):
    page, *_ = graph_browser
    page.evaluate("""async config => {
      const {mountGraph}=await import('/static/graph.js');
      Object.assign(config.phases.verify.gate,{mode:"agent",reviewers:["judge"]});
      config.phases.verify.settings.checks=["test","lint"];
      const host=document.createElement("section");
      document.body.replaceChildren(host);
      const run={phase:"verify",status:"running",story_id:"S1",stories:[{id:"S1"},{id:"S2"}]};
      const graph=mountGraph(host,{config,run});
      window.progress=(stage,story_id="S1",events=[])=>graph.updateRun({...run,story_id,
        map_progress:{stage,reviewer:"judge",check:"lint"}},events);
      window.returnToBuild=e=>graph.updateRun({...run,phase:"build"},[
        e,{kind:"phase_rejected",phase:"verify",story_id:"S1"},
        {kind:"transition",phase:"build",story_id:"S1"}]);
      progress("verify_analysis");
    }""", factory_preset("fast"))
    lane = page.locator('[data-lane="verify"]')
    analysis = lane.locator('[data-step="verify_analysis"]')
    expect(analysis).to_have_text("Анализ результатов")
    expect(analysis).to_have_attribute("data-run-state", "running")
    expect(lane.locator('[data-step="check:lint"] + [data-step="verify_analysis"]')).to_have_count(1)
    arrow = page.locator('.return-link[data-from="verify"][data-to="build"]')
    expect(arrow).to_have_count(0)
    page.evaluate('progress("gate")')
    expect(analysis).to_have_attribute("data-progress", "passed")
    expect(lane.locator('[data-step="reviewer:judge"]')).to_have_attribute("data-run-state", "running")
    decision = event("verify_route", 1, phase="verify", story="S1", route="build", reason="Причина S1")
    page.evaluate('e=>progress("gate","S1",[e])', decision)
    expect(arrow).to_have_count(0)
    analysis.hover()
    expect(page.get_by_role("tooltip")).to_contain_text("Вернуть в Build · Причина S1")
    page.evaluate("returnToBuild", decision)
    expect(arrow).to_have_attribute("data-state", "active")
    expect(arrow).to_have_attribute("data-count", "1")
    arrow.locator("rect").hover()
    expect(page.get_by_role("tooltip")).to_contain_text("Причина S1")
    expect(page.locator(".return-ink")).to_have_css("animation-name", "return-flow")
    page.emulate_media(reduced_motion="reduce")
    expect(page.locator(".return-ink")).to_have_css("animation-name", "none")
    page.evaluate("""e=>progress("verify_analysis","S2",[
      e,{kind:"phase_rejected",phase:"verify",story_id:"S1"},
      {kind:"transition",phase:"build",story_id:"S1"},
      {kind:"phase_completed",phase:"build",story_id:"S1"},
      {kind:"transition",phase:"verify",story_id:"S1"},
      e,{kind:"phase_rejected",phase:"verify",story_id:"S1"},
      {kind:"transition",phase:"build",story_id:"S1"},
      {kind:"phase_completed",phase:"build",story_id:"S1"},
      {kind:"transition",phase:"verify",story_id:"S2"}])""", decision)
    expect(arrow).to_have_attribute("data-state", "past")
    expect(arrow.locator("text")).to_have_text("2")
    expect(page.locator(".return-link")).to_have_count(1)
    page.evaluate('e=>progress("verify_analysis","S2",[e])', decision)
    expect(arrow).to_have_count(0)
    assert "Причина S1" not in analysis.get_attribute("data-help")


def test_verify_log_shows_route_and_reason_in_decisions_and_events(graph_browser):
    page, *_ = graph_browser
    log = new_journal(page)
    call = dict(stage="verify_analysis", session="analysis", agent="executor", runtime="pi")
    route = dict(route="test_first", reason="Исправить ожидание <sample>")
    page.evaluate("pushLog", [
        event("started", 0, phase="verify"),
        event("phase_started", 1, phase="verify", story="S1"),
        event("command_finished", 2, phase="verify", story="S1", command="pytest", exit_code=1),
        event("call_started", 3, phase="verify", story="S1", call_id="v", call=dict(call, status="running")),
        event("agent_message", 4, phase="verify", story="S1", call_id="v", text=json.dumps(route)),
        event("call_completed", 5, phase="verify", story="S1", call_id="v", call=dict(call, status="ok")),
        event("verify_route", 6, phase="verify", story="S1", actor="agent", **route),
    ])
    timeline = log.locator(".journal-timeline")
    expect(timeline.locator("[data-stage=verify_analysis]")).to_contain_text("Анализ результатов · Исполнитель")
    log.get_by_label("Этап журнала").select_option("verify_analysis")
    timeline.get_by_label("Тип шага").select_option("decision")
    decision = timeline.locator(".trace-step")
    expect(decision).to_have_count(1)
    expect(decision).to_contain_text("Вернуть в Test-First")
    expect(decision).to_contain_text("Исправить ожидание <sample>")
    expect(log.locator("sample")).to_have_count(0)
    timeline.get_by_label("Тип шага").select_option("issues")
    expect(decision).to_contain_text("Вернуть в Test-First")
    page.evaluate("pushLog", [
        event("verify_route", 7, phase="verify", story="S2", actor="agent", route="review",
              review_enabled=False, reason="Критерии выполнены"),
    ])
    expect(decision).to_have_count(1)
    timeline.get_by_label("Тип шага").select_option("decision")
    expect(decision.last).to_contain_text("Дальше")
    page.evaluate("pushLog", [
        event("review_route", 8, phase="review", story="S1", actor="agent", route="plan", reason="Уточнить критерии"),
    ])
    log.get_by_label("Этап журнала").select_option("review_analysis")
    expect(decision).to_have_count(1)
    expect(decision).to_contain_text("Выбор агента Review")
    expect(decision).to_contain_text("Вернуть в Plan")
    log.get_by_label("Этап журнала").select_option("verify_analysis")
    log.get_by_role("button", name="Events", exact=True).click()
    expect(log.locator(".mon-list")).to_contain_text("Выбор агента Verify · S1 · Вернуть в Test-First")


def test_verify_demo_distinguishes_analysis_commands_and_writable_tests(graph_browser):
    page, *_ = graph_browser
    data = page.evaluate("""async config=>{
      const {demoContext}=await import("/static/demo-context.js");
      const {planTransition}=await import("/static/transition-plan.js");
      const record={task:{id:"t",prompt:"Task"},hierarchy:{accepted:[]}};
      const phase=config.phases.verify;
      config.phases.test_first.enabled=false;
      phase.settings.post_code=true;
      phase.settings.checks=["test"];
      Object.assign(phase.gate,{mode:"agent",reviewers:["judge"]});
      const preview=scenario=>{
        const plan=planTransition(config,"verify",{scenario},[]);
        const result=demoContext(record,[],{...plan,source:"verify",config,pending:[]});
        return {parts:result.parts.map(p=>p.artifact).filter(Boolean),tools:result.tools,session:result.parameters.session};
      };
      const steps=["incoming","tests","command","gate"].map(preview);
      phase.settings.checks=[];
      const empty=preview("incoming");
      phase.settings.update_map=true;
      return [...steps,empty,preview("update_map"),preview("tests"),preview("incoming")];
    }""", factory_preset("fast"))
    analysis, tests, command, judge, empty, mapping, mapped_tests, mapped_analysis = data
    assert "verify.json" in analysis["parts"] and "verify-decision.json" not in analysis["parts"]
    assert "run_check" in analysis["tools"] and "write" not in analysis["tools"]
    assert analysis["session"] == judge["session"] == "fresh"
    assert "write" in tests["tools"] and "test_paths.md" not in tests["parts"]
    assert "verify.json" not in command["parts"] and "write" not in command["tools"]
    assert {"verify.json", "verify-decision.json"} <= set(judge["parts"])
    assert "verify.json" in empty["parts"]
    assert mapping["session"] == "fresh" and "implementation.md" in mapping["parts"]
    assert not set(mapping["tools"]).intersection({"edit", "write", "run_check"})
    assert "test_paths.md" in mapped_tests["parts"] and "test_paths.md" in mapped_analysis["parts"]
