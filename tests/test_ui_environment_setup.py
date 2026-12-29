"""Automatic preparation stays in preview and Logs without a separate map step."""
import pytest
from playwright.sync_api import expect

from test_ui_graph import close_phase, edit_phase, graph_browser, set_phase_enabled
from test_ui_journal import event, new_journal
from wf_composer.config import factory_preset


def test_setup_is_implicit_and_the_branch_map_has_one_title(graph_browser):
    page, *_ = graph_browser
    step = page.locator('.workflow-route [data-step="environment_setup"]')
    set_phase_enabled(page, "test_first", True)
    expect(step).to_have_count(0)
    editor = edit_phase(page, "test_first")
    expect(editor.locator('[data-step=environment_setup]')).to_have_count(0)
    editor.get_by_role("checkbox", name="Карта ветвлений").check()
    editor.get_by_label("Модель исполнителя").select_option("fixture-executor")
    page.locator(".phase-context-toggle").click()
    context = page.get_by_role("complementary", name="Контекст перехода")
    scenario = context.get_by_label("Сценарий перехода")
    expect(scenario.locator("option:checked")).to_have_text("Карта ветвлений")
    scenario.select_option("environment_setup")
    expect(context.locator(".context-meta")).to_contain_text("fixture-executor")
    expect(context).to_contain_text("Профиль проверок")
    expect(context.locator(".phase-output")).to_contain_text("environment.json")
    close_phase(page, "test_first")
    expect(page.locator('[data-lane=test_first] [data-step]').first).to_have_attribute("data-step", "cfg")
    expect(page.locator('[data-lane=test_first] [data-step=cfg]')).to_have_text("Карта ветвлений")
    set_phase_enabled(page, "test_first", False)
    expect(step).to_have_count(0)
    expect(page.locator('[data-lane=build] [data-step]').first).to_have_attribute("data-step", "implementation")
    set_phase_enabled(page, "verify", False)
    expect(step).to_have_count(0)
    set_phase_enabled(page, "verify", True)
    verify = edit_phase(page, "verify")
    for selected in verify.locator('[data-step^="check:"] input').all():
        if selected.is_checked():
            selected.uncheck()
    close_phase(page, "verify")
    expect(step).to_have_count(0)
    verify = edit_phase(page, "verify")
    verify.locator('[data-step="check:lint"] input').check()
    close_phase(page, "verify")
    expect(step).to_have_count(0)


@pytest.mark.parametrize("cfg,expected", [(True, "cfg"), (False, "tests")])
def test_setup_highlights_next_visible_test_first_step(graph_browser, cfg, expected):
    page, *_ = graph_browser
    config = factory_preset("fast")
    phase = config["phases"]["test_first"]
    phase["enabled"] = True
    phase["settings"]["cfg"] = cfg
    page.evaluate("""async config=>{
      const {mountGraph}=await import('/static/graph.js');
      const host=document.createElement("section");
      document.body.replaceChildren(host);
      const run={phase:"test_first",status:"running",story_id:"S1",stories:[{id:"S1"}]};
      const graph=mountGraph(host,{config,run});
      window.progress=stage=>graph.updateRun({...run,map_progress:{stage}},[]);
      progress("environment_setup");
    }""", config)
    lane = page.locator(".workflow-route [data-lane=test_first]")
    current = lane.locator("[data-run-state=running]")
    expect(current).to_have_count(1)
    expect(current).to_have_attribute("data-step", expected)
    expect(current).to_have_attribute("aria-description", "Подготовка окружения")
    assert "Подготовка окружения" in current.get_attribute("data-help")
    expect(lane.locator("[data-progress=passed]")).to_have_count(0)
    page.evaluate("stage=>progress(stage)", expected)
    expect(current).to_have_attribute("aria-description", "Выполняется")
    assert "Подготовка окружения" not in current.get_attribute("data-help")


def test_setup_marker_follows_the_actual_phase_without_marking_work_done(graph_browser):
    page, *_ = graph_browser
    page.evaluate("""async config=>{
      const {mountGraph}=await import('/static/graph.js');
      const host=document.createElement("section");
      document.body.replaceChildren(host);
      const run={phase:"build",status:"running",story_id:"S1",stories:[{id:"S1"},{id:"S2"}]};
      const graph=mountGraph(host,{config,run});
      const events=[];
      window.progress=(stage,status,story_id="S1",phase="build")=>{
        if(status) events.push({kind:"environment_setup",payload:{status},phase,story_id});
        graph.updateRun({...run,story_id,phase,map_progress:{stage}},events);
      };
      progress("environment_setup","started");
    }""", factory_preset("fast"))
    setup = page.locator('[data-step=environment_setup]')
    expect(setup).to_have_count(0)
    expect(page.locator('[data-lane=build] [data-for-step=implementation]')).to_have_text("S1")
    expect(page.locator('[data-step=implementation]')).to_have_attribute("data-run-state", "running")
    expect(page.locator('[data-step=implementation]')).to_have_attribute("aria-description", "Подготовка окружения")
    page.evaluate('progress("build","completed")')
    expect(page.locator('[data-for-step=implementation]')).to_have_text("S1")
    page.evaluate('progress("build",null,"S2")')
    expect(page.locator('[data-step=implementation]')).to_have_attribute("data-run-state", "running")
    page.evaluate('progress("environment_setup","started","S2","verify")')
    expect(page.locator('[data-lane=verify] [data-run-state=running]')).to_have_count(1)
    expect(page.locator('[data-lane=verify] [data-for-step] .run-marker[data-id=S2]')).to_have_attribute(
        "data-help", "Story · S2 · В работе · Подготовка окружения")


def test_setup_demo_executor_is_read_only_until_profile_ready(graph_browser):
    page, *_ = graph_browser
    setup, build, verify, skipped, tests = page.evaluate("""async config=>{
      const {demoContext}=await import("/static/demo-context.js");
      const {planTransition}=await import("/static/transition-plan.js");
      const record={task:{id:"t",prompt:"Task"},hierarchy:{accepted:[]}};
      function preview(source,scenario) {
        const plan=planTransition(config,source,{scenario},[]);
        const result=demoContext(record,[],{...plan,source,config,pending:[]});
        return {parts:result.parts.map(p=>p.label),tools:result.tools,
          scenarios:plan.scenarios.map(row=>row[0]),model:result.model};
      }
      const steps=[preview("build","environment_setup"),preview("build","incoming"),preview("verify","incoming")];
      config.phases.verify.settings.checks=[];
      steps.push(preview("build","incoming"));
      config.phases.test_first.enabled=true;
      config.phases.verify.settings.checks=["test"];
      return [...steps,preview("test_first","incoming")];
    }""", factory_preset("fast"))
    assert setup["model"] == build["model"]
    assert "Профиль проверок" in setup["parts"] and "Инструкция роли" not in setup["parts"]
    assert "environment.json" not in setup["parts"]
    assert {"read", "read_artifact", "story_read", "story_note"} <= set(setup["tools"])
    assert not {"edit", "write", "project_diff", "run_check"} & set(setup["tools"])
    assert "write" in build["tools"]
    assert "environment.json" in build["parts"] and "environment.json" in verify["parts"]
    assert "environment_setup" not in verify["scenarios"] + skipped["scenarios"]
    assert "environment.json" not in skipped["parts"]
    assert "run_check" in tests["tools"] and "environment_setup" in tests["scenarios"]


def test_setup_log_includes_installation_and_decision(graph_browser):
    page, *_ = graph_browser
    log = new_journal(page)
    call = dict(stage="environment_setup", session="executor", agent="executor", runtime="pi")
    page.evaluate("pushLog", [
        event("phase_started", 0, phase="build"),
        event("environment_setup", 1, phase="build", status="started", text="Подготовка окружения проверок"),
        event("call_started", 2, phase="build", call_id="s", call=dict(call, status="running")),
        event("agent_message", 3, phase="build", call_id="s", text='{"action":"install","reason":"Нужен пакет"}'),
        event("call_completed", 4, phase="build", call_id="s", call=dict(call, status="ok")),
        event("environment_setup", 5, phase="build", status="installed", text="Пакет установлен"),
        event("artifact", 6, phase="build", name="environment.json"),
        event("environment_setup", 7, phase="build", status="completed", text="Профиль сохранён"),
        event("artifact", 8, phase="build", name="implementation.md"),
    ])
    log.get_by_label("Этап журнала").select_option("environment_setup")
    timeline = log.locator(".journal-timeline")
    expect(timeline.locator("[data-stage=environment_setup]")).to_contain_text("Подготовка окружения · Исполнитель")
    expect(timeline).to_contain_text("Предложена установка")
    expect(timeline).to_contain_text("Пакет установлен")
    expect(timeline.locator("[data-kind=artifact]")).to_contain_text("environment.json")
    expect(timeline).not_to_contain_text("implementation.md")
    log.get_by_role("button", name="Events", exact=True).click()
    expect(log.locator(".mon-list")).to_contain_text("Подготовка окружения")
    expect(log.locator(".mon-list")).to_contain_text("Пакет установлен")
