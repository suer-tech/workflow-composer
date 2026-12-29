import json
import re
from threading import Thread
from urllib.parse import urlencode

import pytest

from wf_composer.projects import create_task, open_project
from wf_composer.server import create_server


@pytest.fixture
def graph_browser(tmp_path, monkeypatch):
    from playwright.sync_api import sync_playwright
    model_home = tmp_path / "codex"
    model_home.mkdir()
    (model_home / "models_cache.json").write_text(json.dumps({"models": [
        {"slug": "fixture-executor", "context_window": 32000, "supported_reasoning_levels":[{"effort":"high"},{"effort":"low"}]}, {"slug": "fixture-judge"},
    ]}))
    monkeypatch.setenv("CODEX_HOME", str(model_home))
    server = create_server(tmp_path / "data", port=0)
    project = open_project(server.app.store, tmp_path / "repo")
    task = create_task(server.app.store, project["id"], "Настройка графа")
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900}, locale="ru-RU")
                page.goto(server.origin + "/#" + urlencode({"p": project["id"], "v": "graph", "t": task["id"]}))
                page.get_by_role("heading", name="Карта фаз").wait_for()
                yield page, server.app, project["id"], task["id"]
            finally:
                browser.close()
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def edit_phase(page, phase):
    active = page.locator(".phase-form[data-editing]")
    if active.count():
        close_phase(page, active.get_attribute("data-lane"))
    page.locator(f'[data-phase="{phase}"] .phase-title').click()
    lane = page.locator(f'[data-lane="{phase}"][data-editing]')
    lane.locator(".phase-dialog-heading").wait_for()
    return lane


def close_phase(page, phase):
    page.locator(f'[data-lane="{phase}"][data-editing] .phase-close').click()
    page.locator(".phase-dialog").wait_for(state="detached")


def set_phase_enabled(page, phase, enabled):
    switch = edit_phase(page, phase).get_by_role("switch")
    if switch.get_attribute("aria-checked") != str(enabled).lower():
        switch.click()
    close_phase(page, phase)


def expand_step(lane, step):
    block = lane.locator(f'[data-step="{step}"]')
    block.locator("summary").first.click()
    return block


def test_bundled_prompts_match_demo_and_editor(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, _ = graph_browser
    snapshot = app.settings.prompt_snapshot(pid, include_defaults=True)
    demo = page.evaluate("""async () => (await import("/static/default-prompts.js")).effectivePrompts([])""")
    assert demo == snapshot
    lane = edit_phase(page, "plan")
    expect(lane.get_by_label("Промпт исполнителя")).to_have_value(snapshot["plan"]["executor"]["text"])
    expect(lane.locator(".timeline-general .prompt-version")).to_have_text("Встроенная инструкция")
    assert app.settings.prompt_snapshot(pid) == {}


def test_explicit_cli_and_reasoning_round_trip(graph_browser):
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    lane = edit_phase(page, "plan")
    general = lane.locator(".timeline-general")
    model = general.get_by_label("Модель исполнителя")
    model.select_option("fixture-executor")
    level = general.get_by_label("Уровень рассуждений")
    expect(level.locator("option")).to_have_text(["Auto", "Low", "High"])
    level.select_option("high")
    page.locator(".phase-context-toggle").click()
    panel = page.get_by_role("complementary", name="Контекст перехода")
    expect(panel.locator(".context-meta")).to_contain_text("Codex CLI")
    expect(panel.locator(".context-meta")).to_contain_text("Рассуждения · high")
    expect(panel.get_by_role("progressbar")).to_have_attribute("aria-valuemax","32000")
    expect(panel.locator(".token-budget")).to_contain_text("Оценка по видимому тексту")
    close_phase(page,"plan")
    assert app.workflow(tid)["phases"]["plan"]["model_options"] == {"executor":{"thinking":"high"}}
    edit_phase(page,"plan")
    expect(level).to_have_value("high")
    model.select_option("cli/default")
    expect(level).to_be_disabled()
    close_phase(page,"plan")
    phase = app.workflow(tid)["phases"]["plan"]
    assert phase["model"] == "cli/default"
    assert "model_options" not in phase


def test_model_editor_and_demo_ignore_legacy_token_caps_but_keep_usage(graph_browser):
    from playwright.sync_api import expect
    from wf_composer.config import factory_preset
    page, *_ = graph_browser
    result = page.evaluate("""async config => {
      const {modelSettings}=await import("/static/model-settings.js");
      const {demoContext,demoModels}=await import("/static/demo-context.js");
      const {documentDelivery,requestUsage}=await import("/static/context-usage.js");
      const model=demoModels[0],phase=config.phases.plan;
      phase.model=model.id;
      phase.model_options={executor:{max_tokens:512,thinking:"high"}};
      const root=document.createElement("section"), label=document.createElement("label");
      const select=document.createElement("select"), usage=document.createElement("div");
      select.add(new Option(model.id,model.id));
      label.append(select);
      root.append(label,usage);
      document.body.replaceChildren(root);
      modelSettings({select,phases:config.phases,id:"plan",recipient:"executor",role:null,
        catalog:()=>[{...model,max_tokens:4096}],opened:new Set(),update:()=>{}});
      const record={task:{id:"t",prompt:"Task"},hierarchy:{accepted:[]}};
      const preview=demoContext(record,[],{source:"plan",target:"plan",config,scenario:"incoming",pending:[]});
      const request={session_restored:true,pi:{context_window:1000,usage:[
        {input_tokens:300,output_tokens:44,cached_input_tokens:50}]}};
      requestUsage(usage,request,[],0);
      return {delivery:documentDelivery(request),parameters:preview.parameters,
        caps:demoModels.some(m=>Object.hasOwn(m,"max_tokens"))};
    }""", factory_preset("fast"))
    assert not result["caps"]
    assert result["parameters"] == {"thinking": "high"}
    assert "передал документы целиком" in result["delivery"][0]
    assert "Файл сессии недоступен" not in result["delivery"][0]
    expect(page.get_by_label("Токены ответа")).to_have_count(0)
    expect(page.get_by_label("Уровень рассуждений")).to_have_value("high")
    expect(page.get_by_role("progressbar")).to_have_attribute("aria-valuemax", "1000")
    expect(page.locator(".token-budget")).to_contain_text("Свободно 700")
    expect(page.locator(".token-budget")).to_contain_text("Из кэша 50")
    expect(page.locator(".token-budget")).to_contain_text("Выход 44")


def test_unified_phase_context_and_saved_assembly(graph_browser):
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    panel = page.get_by_role("complementary", name="Контекст перехода")
    output = panel.get_by_role("region", name="Результат фазы")
    enrich = edit_phase(page,"enrich")
    expect(panel).to_be_hidden()
    enrich.locator(".phase-context-toggle").click()
    expect(panel).to_be_visible()
    expect(output).to_contain_text("context_pack.md")
    expect(output).to_contain_text("Project glossary")
    enrich.get_by_label("Глоссарий",exact=True).uncheck()
    expect(output).not_to_contain_text("Project glossary")
    assert app.workflow(tid)["phases"]["enrich"]["settings"]["use_glossary"]
    plan = edit_phase(page,"plan")
    page.locator(".phase-context-toggle").click()
    expect(output).to_contain_text("plan.md")
    expect(panel.locator(".context-repeat").first).to_contain_text("Задача")
    expect(panel).to_contain_text("Полные дубли исключены")
    heading = plan.locator(".timeline-editor").bounding_box()
    assert panel.bounding_box()["x"] >= heading["x"] + heading["width"]
    assert abs(panel.bounding_box()["y"] - plan.locator(".timeline-editor").bounding_box()["y"]) < 1
    assert panel.evaluate("""panel => panel.querySelector('.phase-output').getBoundingClientRect().top >=
        panel.querySelector('.request-content').getBoundingClientRect().bottom""")
    panel.get_by_label("Включить · Задача").uncheck()
    expect(panel).to_contain_text("Текст задачи остался внутри блока")
    panel.get_by_role("button",name="Текст запроса").click()
    expect(panel.locator(".request-content pre")).not_to_contain_text("Task: ")
    expect(panel.locator(".request-content pre")).to_contain_text("Вопросы и ответы")
    close_phase(page,"plan")
    assert app.workflow(tid)["phases"]["plan"]["input_exclusions"] == {"executor":["task"]}
    page.reload()
    edit_phase(page,"plan")
    page.locator(".phase-context-toggle").click()
    expect(panel.get_by_label("Включить · Задача")).not_to_be_checked()
    panel.get_by_text("Восстановить стандартный состав").click()
    expect(panel.get_by_label("Включить · Задача")).to_be_checked()
    panel.get_by_label("Свернуть контекст").click()
    expect(panel).to_have_count(0)
    page.locator(".phase-context-toggle").click()
    expect(panel).to_be_visible()
    panel.get_by_label("Свернуть контекст").click()
    expect(panel).to_have_count(0)
    verify = edit_phase(page,"verify")
    page.locator(".phase-context-toggle").click()
    assert "input_exclusions" not in app.workflow(tid)["phases"]["plan"]
    expect(output).to_contain_text("test, lint")
    verify.get_by_label("Мутационные тесты",exact=True).check()
    expect(output).to_contain_text("test, lint, mutation")
    for width in (360,1024,1440):
        page.set_viewport_size({"width":width,"height":875})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert_map_geometry(page)
    close_phase(page,"verify")
    expect(output).to_have_count(0)


def test_input_choices_are_scoped_to_reviewer_and_gate(graph_browser):
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    lane = edit_phase(page,"review")
    lane.locator('[data-step="role:security"]').get_by_role("checkbox").check()
    lane.locator('[data-step="reviewer:security"]').get_by_role("checkbox").check()
    page.locator(".phase-context-toggle").click()
    panel = page.get_by_role("complementary", name="Контекст перехода")
    agent = panel.get_by_label("Получатель запроса")
    agent.select_option("security")
    task = panel.get_by_label("Включить · Задача")
    task.uncheck()
    expect(panel).to_contain_text("Исключено")
    agent.select_option("correctness")
    expect(task).to_be_checked()
    panel.get_by_label("Сценарий перехода").select_option("gate")
    agent.select_option("security")
    expect(task).to_be_checked()
    panel.get_by_label("Включить · plan.md").uncheck()
    expect(panel).to_contain_text("Результат фазы")
    close_phase(page,"review")
    assert app.workflow(tid)["phases"]["review"]["input_exclusions"] == {
        "reviewer:security":["task"],"gate:security":["plan.md"]}
    edit_phase(page,"build")
    page.locator(".phase-context-toggle").click()
    panel.get_by_label("Сценарий перехода").select_option("defect")
    expect(panel).to_contain_text("Замечания Verify")
    panel.get_by_label("Включить · Замечания").uncheck()
    expect(panel).not_to_contain_text("Замечания Verify")
    close_phase(page,"build")


def test_historical_context_in_monitor_and_editor_matches_sent_prompt(graph_browser):
    from playwright.sync_api import expect
    from wf_composer.config import factory_preset
    page, app, pid, tid = graph_browser
    calls = []

    def runner(**request):
        calls.append(request["prompt"])
        return dict(text="A plan",status="ok",input_tokens=27,output_tokens=3)

    app.engine.runner = runner
    cfg = factory_preset("fast")
    for key, phase in cfg["phases"].items():
        phase["enabled"] = key in ("enrich","plan")
    cfg["phases"]["enrich"]["settings"]["briefing"] = False
    app.settings.save_prompt(pid,"plan","executor","Literal <button>no injection</button>")
    app.settings.save_workflow(tid,cfg)
    page.reload()
    page.get_by_role("button",name="Запустить задачу").click()
    page.get_by_role("button",name="Запустить",exact=True).click()
    expect(page.locator(".mon-meta")).to_contain_text("Завершён",timeout=12000)
    page.locator('[data-phase=enrich] .phase-title').click()
    page.locator(".phase-context-toggle").click()
    panel = page.locator(".transition-context")
    expect(panel.locator(".context-route")).to_have_text("Enrich → Plan")
    expect(panel.locator(".context-meta")).to_contain_text("Вход модели · 27")
    expect(panel.locator(".context-meta")).to_contain_text("Фактический запрос")
    panel.get_by_role("button",name="Текст запроса").click()
    assert panel.locator(".request-content pre").text_content() == calls[0]
    expect(panel.locator("pre button")).to_have_count(0)
    close_phase(page,"enrich")
    page.get_by_role("button",name="Этапы",exact=True).click()
    app.settings.save_prompt(pid,"plan","executor","Edited later")
    edit_phase(page,"plan")
    page.locator(".phase-context-toggle").click()
    panel = page.get_by_role("complementary", name="Контекст перехода")
    panel.get_by_role("button",name="Текст запроса").click()
    expect(panel.locator(".request-content pre")).to_contain_text("Edited later")
    panel.get_by_label("Источник контекста").select_option(index=1)
    expect(panel.locator(".request-content pre")).to_contain_text("Literal")
    assert panel.locator(".request-content pre").text_content() == calls[0]
    output = panel.get_by_role("region", name="Результат фазы")
    output.locator("summary").first.click()
    expect(output.locator("pre")).to_have_text("A plan")
    assert len(calls) == 1


def test_workflow_diagram_tracks_effective_phases_and_commit(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    diagram = page.get_by_role("region", name="Схема воркфлоу")
    route = diagram.get_by_role("heading")
    expect(diagram.locator("[data-toggle-phase], .timeline-quick-toggle")).to_have_count(0)
    expect(diagram.get_by_role("switch")).to_have_count(0)
    for phase in ("architect", "test_first", "approve"):
        set_phase_enabled(page, phase, True)
    commit = page.get_by_role("button", name="Commit · автокоммит")
    if commit.get_attribute("aria-pressed") == "false":
        commit.click()
    expect(route).to_have_text(["Enrich", "Architect", "Plan", "Test-First", "Build", "Verify", "Review", "Approve", "Commit"])
    set_phase_enabled(page, "plan", False)
    for width in (390, 1280):
        page.set_viewport_size({"width": width, "height": 900})
        bars = diagram.locator(".workflow-steps > li")
        assert bars.evaluate_all("""nodes => nodes.every((node, i) => {
          const box = node.getBoundingClientRect();
          const prev = node.previousElementSibling?.getBoundingClientRect();
          const text = document.createRange();
          text.selectNodeContents(node);
          const oneLine = text.getClientRects().length === 1;
          return (!oneLine || Math.abs(box.height - 38) < 1) &&
            box.width > 0 && box.right <= innerWidth &&
            (getComputedStyle(node.closest(".workflow-route")).display==="grid" || !i || box.top > nodes[i-1].getBoundingClientRect().bottom) &&
            (!prev || (box.left > prev.left && Math.abs(box.top - prev.bottom - 6) < 1));
        })""")
        expect(page.locator(".command-bar, #input-mode, #footer-commands")).to_have_count(0)
        if width == 1280:
            headings = route.all()
            assert headings[0].bounding_box()["y"] == headings[-1].bounding_box()["y"]
            first_steps = diagram.locator(".lane-content li:first-child")
            assert first_steps.evaluate_all("""nodes => nodes.every((node, i) => !i ||
                Math.abs(node.getBoundingClientRect().top -
                  nodes[i-1].getBoundingClientRect().bottom - 6) < 1)""")
    set_phase_enabled(page, "plan", True)
    commit.click()
    expect(route.last).to_have_text("Approve")
    commit.click()
    set_phase_enabled(page, "build", False)
    expect(route).to_have_text(["Enrich", "Architect", "Plan", "Test-First", "Review"])
    expect(diagram.locator(".workflow-omitted .phase-title")).to_have_text(["Build", "Verify", "Approve"])
    for phase in ("enrich", "architect", "plan", "test_first", "review"):
        set_phase_enabled(page, phase, False)
    expect(diagram.get_by_text("Нет участвующих фаз")).to_be_visible()
    expect(route).to_have_count(0)


def test_timeline_follows_selected_steps_in_engine_order(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    timeline = page.get_by_role("region", name="Схема воркфлоу")
    enrich = timeline.locator("[data-lane=enrich] li")
    editor = edit_phase(page, "enrich")
    editor.get_by_label("Исследование кода", exact=True).uncheck()
    close_phase(page, "enrich")
    expect(enrich.filter(has_text="Исследование")).to_have_count(0)
    editor = edit_phase(page, "enrich")
    editor.get_by_label("Исследование кода", exact=True).check()
    editor.get_by_text("Настройки брифинга", exact=True).click()
    editor.get_by_label("Кто отвечает").select_option("ai_panel")
    editor.get_by_label("Глубина брифинга").select_option("medium")
    close_phase(page, "enrich")
    expect(enrich).to_have_text(["Глоссарий", "Брифинг", "Отбор правил", "Исследование кода", "Сборка контекста"], use_inner_text=True)
    enrich.nth(1).hover()
    expect(page.get_by_role("tooltip")).to_contain_text("AI-консилиум · Средний · до 7 вопросов")
    expect(enrich.last).to_have_attribute("data-help", re.compile("Автоматически"))
    verify = edit_phase(page, "verify")
    checks = timeline.locator("[data-lane=verify] li")
    tests = verify.get_by_label("Запуск тестов", exact=True)
    tests.uncheck()
    tests.check()
    close_phase(page, "verify")
    assert checks.all_text_contents().index("Запуск тестов") < checks.all_text_contents().index("Линтер")


def test_enrich_editor_changes_components_and_saves_on_close(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, tid = graph_browser
    diagram = page.get_by_role("region", name="Схема воркфлоу")
    open_editor = diagram.get_by_role("button", name="Открыть настройки Enrich")
    lane = diagram.locator("[data-lane=enrich][data-editing]")
    steps = lane.locator(".workflow-steps > li")
    headings = diagram.locator(".workflow-lane > h4")
    original_width = headings.first.bounding_box()["width"]
    expect(diagram.locator("[data-edit-phase]")).to_have_count(0)
    open_editor.click()
    general = lane.locator(".timeline-general")
    model = general.get_by_role("combobox", name="Модель исполнителя")
    expect(model.locator("option:checked")).to_have_text("Модель окружения")
    for label in ("Общие настройки фазы", "Модель исполнителя", "Фаза включена"):
        expect(general.get_by_text(label, exact=True)).to_have_count(0)
    prompt = general.get_by_text("Промпт", exact=True)
    prompt.click()
    expect(general.get_by_label("Промпт исполнителя")).to_be_visible()
    prompt.click()
    assert general.bounding_box()["y"] < steps.first.bounding_box()["y"]
    assert headings.first.bounding_box()["width"] == original_width
    assert steps.evaluate_all("""steps => steps.every(step =>
        step.getBoundingClientRect().right <= step.closest('.phase-form').getBoundingClientRect().right)""")
    heading = lane.locator(".phase-dialog-heading")
    phase_toggle = heading.get_by_role("switch", name="Фаза Enrich")
    close_editor = heading.get_by_role("button", name="Сохранить и закрыть настройки Enrich")
    expect(lane.get_by_role("button", name="Сохранить и закрыть", exact=True)).to_have_count(0)
    expect(phase_toggle).to_have_text("Включена")
    assert close_editor.bounding_box()["x"] - (phase_toggle.bounding_box()["x"] + phase_toggle.bounding_box()["width"]) >= 10
    assert model.bounding_box()["x"] + model.bounding_box()["width"] <= heading.bounding_box()["x"] + heading.bounding_box()["width"]
    expect(phase_toggle).to_be_checked()
    phase_toggle.click()
    expect(phase_toggle).not_to_be_checked()
    expect(phase_toggle).to_be_focused()
    expect(steps.locator("xpath=self::*[@data-active='true']")).to_have_count(0)
    phase_toggle.click()
    expect(phase_toggle).to_be_checked()
    optional = lane.locator('[data-step="code_research"]')
    research = optional.get_by_role("checkbox")
    research_x = optional.bounding_box()["x"]
    research.uncheck()
    expect(optional).to_have_attribute("data-active", "false")
    assert optional.bounding_box()["x"] == research_x
    research.check()
    expect(optional).to_have_attribute("data-active", "true")
    expect(lane.get_by_label("Глубина брифинга")).to_be_hidden()
    lane.get_by_text("Настройки брифинга", exact=True).click()
    lane.get_by_label("Глубина брифинга").select_option("medium")
    lane.get_by_text("Сборка контекста", exact=True).click()
    lane.get_by_label("Режим сборки контекста").select_option("human_edit")
    lane.get_by_label("Модель исполнителя").select_option("fixture-executor")
    gate = lane.locator('[data-step="gate"]')
    reviewers = lane.locator("[data-step^='reviewer:']")
    expect(reviewers).to_have_count(5)
    expect(reviewers.first.get_by_role("checkbox")).to_be_enabled()
    expect(gate).to_have_count(0)
    human = lane.locator('[data-step="human"]')
    expect(human).to_have_attribute("data-active", "false")
    for label in ("Режим проверки", "Добавить ревьюера", "Общая модель ревьюеров", "Промпт ревьюера"):
        expect(lane.get_by_label(label, exact=True)).to_have_count(0)
    judge = reviewers.get_by_role("checkbox", name="Судья")
    security = lane.locator('[data-step="reviewer:security"]')
    security_toggle = security.get_by_role("checkbox")
    expect(judge).not_to_be_checked()
    expect(security.get_by_label("Модель · Безопасность")).to_be_hidden()
    security_toggle.check()
    expect(gate).to_have_attribute("data-active", "true")
    expect(security.locator("details.timeline-disclosure")).to_have_attribute("open", "")
    security.get_by_label("Модель · Безопасность").select_option("fixture-judge")
    security.get_by_label("Промпт · Безопасность", exact=True).fill("Проверь итог брифинга.")
    security_toggle.uncheck()
    expect(security.get_by_label("Модель · Безопасность")).to_be_hidden()
    expect(gate).to_have_count(0)
    security_toggle.check()
    expect(security.get_by_label("Модель · Безопасность")).to_have_value("fixture-judge")
    expect(security.get_by_label("Промпт · Безопасность", exact=True)).to_have_value("Проверь итог брифинга.")
    gate.get_by_text("Параметры проверки", exact=True).click()
    limit = gate.get_by_label("Лимит повторов при отклонении")
    limit.fill("-1")
    common = gate.get_by_label("Общая модель ревьюеров")
    common.select_option("fixture-judge")
    expect(common).to_have_value("")
    expect(limit).to_have_value("-1")
    expect(limit).to_be_focused()
    human.get_by_role("checkbox").click()
    expect(human.get_by_role("checkbox")).not_to_be_checked()
    expect(limit).to_have_value("-1")
    close_editor.click()
    expect(limit).to_be_focused()
    limit.fill("4")
    card = page.locator(".graph-node[data-phase=enrich]")
    expect(lane.get_by_label("Глубина брифинга")).to_have_value("medium")
    expect(limit).to_have_value("4")
    assert app.workflow(tid)["phases"]["enrich"]["model"] != "fixture-executor"
    close_editor.click()
    expect(page.locator(".phase-dialog")).to_have_count(0)
    expect(lane.locator("input,select,textarea")).to_have_count(0)
    expect(diagram.locator("[data-step=enrichment]")).to_have_attribute("data-help", re.compile("Черновик с правкой человеком"))
    saved = app.settings.get_workflow(tid)["phases"]["enrich"]
    assert saved["settings"]["code_research"] and saved["gate"]["max_retries"] == 4
    assert saved["gate"]["reviewers"] == ["security"]
    assert saved["gate"]["reviewer_models"]["security"] == "fixture-judge"
    assert app.settings.prompt_snapshot(pid)["enrich"]["reviewer:security"]["text"] == "Проверь итог брифинга."
    card.get_by_role("button", name="Открыть настройки Enrich").click()
    expect(page.locator(".graph-inspector")).to_have_count(0)
    expect(lane.get_by_role("checkbox", name="Безопасность", exact=True)).to_be_checked()
    expect(lane.get_by_label("Режим проверки", exact=True)).to_have_count(0)
    expect(lane.get_by_label("Общая модель ревьюеров", exact=True)).to_be_visible()
    expect(lane.get_by_label("Промпт ревьюера", exact=True)).to_be_visible()
    expect(lane.get_by_label("Промпт · Безопасность", exact=True)).to_have_value("Проверь итог брифинга.")
    page.reload()
    open_editor.click()
    expect(lane.get_by_label("Модель исполнителя")).to_have_value("fixture-executor")
    expect(security_toggle).to_be_checked()
    expect(judge).not_to_be_checked()
    expect(security.get_by_label("Модель · Безопасность")).to_be_hidden()
    security.get_by_label("Настройки · Безопасность").click()
    expect(security.get_by_label("Модель · Безопасность")).to_have_value("fixture-judge")
    expect(security.get_by_label("Промпт · Безопасность", exact=True)).to_have_value("Проверь итог брифинга.")
    page.set_viewport_size({"width": 390, "height": 844})
    lane.get_by_text("Настройки брифинга", exact=True).click()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    lane.get_by_label("Глубина брифинга").select_option("short")
    lane.get_by_label("Брифинг", exact=True).uncheck()
    expect(lane.get_by_label("Глубина брифинга")).to_have_count(0)
    page.route("**/config", lambda route: route.fulfill(status=503, content_type="application/json",
                                                         body='{"error":"offline"}'))
    close_editor.click()
    expect(lane.locator(".timeline-save-error")).not_to_be_empty()
    page.unroute("**/config")
    close_editor.click()
    expect(page.locator(".phase-dialog")).to_have_count(0)
    assert app.workflow(tid)["phases"]["enrich"]["settings"]["depth"] == "short"
    assert app.workflow(tid)["phases"]["enrich"]["settings"]["briefing"] is False
    expect(diagram.locator(".workflow-steps > li").filter(has_text="Брифинг")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_enrich_gate_checkboxes_save_all_modes(graph_browser):
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    diagram = page.get_by_role("region", name="Схема воркфлоу")
    open_editor = diagram.get_by_role("button", name="Открыть настройки Enrich")
    close_editor = diagram.get_by_role("button", name="Сохранить и закрыть настройки Enrich")
    human = diagram.get_by_role("checkbox", name="Решение человека", exact=True)
    security = diagram.get_by_role("checkbox", name="Безопасность", exact=True)
    judge = diagram.get_by_role("checkbox", name="Судья", exact=True)
    for checkbox, checked, expected_mode, reviewers in [
        (human, True, "human", []),
        (security, True, "hybrid", ["security"]),
        (human, False, "agent", ["security"]),
        (security, False, "off", []),
    ]:
        open_editor.click()
        expect(judge).not_to_be_checked()
        checkbox.set_checked(checked)
        expect(checkbox).to_be_checked(checked=checked)
        close_editor.click()
        expect(page.locator(".phase-dialog")).to_have_count(0)
        saved = app.settings.get_workflow(tid)["phases"]["enrich"]["gate"]
        assert (saved["mode"], saved["reviewers"]) == (expected_mode, reviewers)


def test_timeline_editors_save_phase_specific_settings(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, tid = graph_browser
    diagram = page.get_by_role("region", name="Схема воркфлоу")

    def open_editor(phase, title):
        lane = edit_phase(page,phase)
        expect(lane.get_by_role("switch", name=f"Фаза {title}")).to_be_visible()
        expect(diagram.locator("[data-editing]")).to_have_count(1)
        expect(lane.get_by_label("Режим проверки", exact=True)).to_have_count(0)
        assert lane.locator("[data-step]").evaluate_all("""bars =>
            bars.length > 0 && bars.every(bar => bar.dataset.help && !bar.dataset.help.includes('undefined'))""")
        return lane

    architect = open_editor("architect", "Architect")
    architect.get_by_role("checkbox", name="Диаграмма Mermaid").check()
    architect.get_by_role("checkbox", name="Безопасность", exact=True).check()
    architect.get_by_role("checkbox", name="Решение человека", exact=True).check()
    expand_step(architect, "human").get_by_label("Когда запрашивать решение").select_option("on_findings")
    architect.locator('[data-step="reviewer:security"]').get_by_label("Модель · Безопасность").select_option("fixture-judge")

    plan = open_editor("plan", "Plan")
    expand_step(plan, "engine").get_by_label("Движок SDD").select_option("openspec")
    expand_step(plan, "decomposition_mode").get_by_label("Декомпозиция", exact=True).select_option("auto")

    test_first = open_editor("test_first", "Test-First")
    phase_switch = test_first.get_by_role("switch")
    if phase_switch.get_attribute("aria-checked") == "false":
        phase_switch.click()
    expect(phase_switch).to_be_checked()
    test_first.get_by_role("checkbox", name="Карта ветвлений").check()

    build = open_editor("build", "Build")
    implementation = expand_step(build, "implementation")
    implementation.get_by_role("checkbox", name="Доступ к браузеру").check()
    implementation.get_by_label("Лимит исправлений Build").fill("5")

    verify = open_editor("verify", "Verify")
    verify.get_by_role("checkbox", name="Мутационные тесты").check()
    expand_step(verify, "language").get_by_label("Язык команд проекта").fill("python")
    verify.get_by_text("Промпт", exact=True).click()
    verify.get_by_label("Промпт исполнителя").fill("Проверь результаты тестов.")

    review = open_editor("review", "Review")
    participants = review.locator('[data-step="role:security"]')
    participants.get_by_role("checkbox", name="Безопасность").check()
    participants.get_by_label("Модель · Безопасность").select_option("fixture-executor")
    expand_step(review, "thresholds").get_by_label("Дублирование, %").fill("11")
    expand_step(review, "clean_runs_required").get_by_label("Чистых раундов подряд").fill("3")

    approve = open_editor("approve", "Approve")
    condition = expand_step(approve, "condition")
    condition.get_by_label("Участие человека").select_option("any_trigger")
    condition.get_by_role("checkbox", name="Подтверждено замечание по безопасности").check()
    approve.get_by_role("checkbox", name="Безопасность", exact=True).check()
    expect(approve.get_by_role("checkbox", name="Решение человека")).to_have_count(0)
    approve.get_by_role("button", name="Сохранить и закрыть настройки Approve").click()
    expect(diagram.locator("[data-editing]")).to_have_count(0)

    saved = app.settings.get_workflow(tid)["phases"]
    assert saved["architect"]["settings"]["mermaid"]
    gate = saved["architect"]["gate"]
    assert (gate["mode"], gate["human_condition"], gate["reviewers"]) == ("hybrid", "on_findings", ["security"])
    assert gate["reviewer_models"]["security"] == "fixture-judge"
    assert saved["plan"]["settings"]["engine"] == "openspec"
    assert saved["plan"]["settings"]["decomposition_mode"] == "auto"
    assert saved["test_first"]["enabled"] and saved["test_first"]["settings"]["cfg"]
    assert saved["build"]["settings"]["browser_tool"] and saved["build"]["settings"]["max_corrections"] == 5
    assert "mutation" in saved["verify"]["settings"]["checks"]
    assert saved["verify"]["settings"]["language"] == "python"
    assert app.settings.prompt_snapshot(pid)["verify"]["executor"]["text"] == "Проверь результаты тестов."
    assert "security" in saved["review"]["settings"]["roles"]
    assert saved["review"]["settings"]["thresholds"]["duplication"] == 11
    assert saved["review"]["settings"]["clean_runs_required"] == 3
    assert saved["review"]["gate"]["reviewer_models"]["security"] == "fixture-executor"
    assert saved["approve"]["settings"]["condition"] == "any_trigger"
    assert "security" in saved["approve"]["settings"]["triggers"]
    assert "security" in saved["approve"]["gate"]["reviewers"]


def test_timeline_review_return_paths_follow_limits(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    diagram = page.get_by_role("region", name="Схема воркфлоу")
    review = diagram.locator("[data-lane=review]")
    note = page.locator(".graph-map [data-phase=review] .phase-title")
    expect(note).to_have_attribute("title", re.compile("исполнитель Review проверяет заключения и выбирает маршрут"))
    defect = review.locator("[data-return-kind=defect]")
    expect(defect).to_have_count(0)
    expect(review.locator("[data-return-kind=clean]")).to_have_attribute("data-return-to", "review")
    expect(review.locator("[data-return-kind=gate]")).to_have_count(0)
    editor = edit_phase(page, "review")
    assert editor.get_by_role("switch").bounding_box()["width"] >= 26
    assert editor.locator(".graph-field:has(input[type=checkbox])").first.bounding_box()["height"] >= 26
    gate = expand_step(editor, "gate")
    expect(editor.get_by_label("Режим проверки")).to_have_count(0)
    expect(gate.get_by_label("Лимит повторов при отклонении")).to_have_count(0)
    editor.get_by_label("Судья", exact=True).check()
    expect(gate.get_by_label("Лимит повторов при отклонении")).to_be_visible()
    close_phase(page, "review")
    retry = review.locator("[data-return-kind=gate]")
    expect(retry).to_have_attribute("data-return-to", "review")
    for width in (390, 1280):
        page.set_viewport_size({"width": width, "height": 900})
        assert_map_geometry(page)
    editor = edit_phase(page, "review")
    editor.get_by_label("Лимит повторов при отклонении").fill("0")
    expand_step(editor, "clean_runs_required").get_by_label("Чистых раундов подряд").fill("1")
    close_phase(page, "review")
    expect(retry).to_have_count(0)
    expect(note).to_have_attribute("title", re.compile("Отказ на выходе → решение человека"))
    expect(review.locator('[data-step="reviewer:judge"]')).to_have_attribute("data-help", re.compile("Отклонено → решение человека"))
    expect(review.locator("[data-return-kind=clean]")).to_have_count(0)
    build = edit_phase(page, "build")
    expand_step(build, "implementation").get_by_label("Лимит исправлений Build").fill("0")
    close_phase(page, "build")
    expect(defect).to_have_count(0)
    expect(note).to_have_attribute("title", re.compile("Лимит исправлений на Story · 0"))
    expect(review.locator("[data-step=verdict]")).to_have_attribute("data-help", re.compile("анализирует заключения"))
    set_phase_enabled(page, "review", False)
    expect(review).to_have_count(0)
    expect(diagram.locator(".workflow-returns > path")).to_have_count(0)


def test_graph_build_dependencies_and_gate_role_settings(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, tid = graph_browser
    nodes = page.locator(".graph-node")
    assert sorted(nodes.evaluate_all("nodes => nodes.map(n => n.dataset.phase)")) == sorted([
        "enrich", "architect", "plan", "test_first", "build", "verify", "review", "approve"])
    page.locator('[data-phase=build]').locator(".phase-title").click()
    enabled = page.get_by_role("switch", name="Фаза Build")
    enabled.click()
    close_phase(page,"build")
    for phase in ("verify", "approve"):
        expect(page.locator(f'[data-phase={phase}]')).to_contain_text("Пропуск · Build выключен")
    expect(page.locator("[data-phase=review]")).to_have_attribute("data-state", "on")
    expect(page.locator("[data-lane=review] [data-return-kind=defect]")).to_have_count(0)
    set_phase_enabled(page,"build",True)
    expect(page.locator('[data-phase=verify]')).to_have_attribute("data-state", "on")
    page.locator('[data-phase=plan]').locator(".phase-title").click()
    plan = page.locator("[data-lane=plan][data-editing]")
    expand_step(plan, "engine").get_by_label("Движок SDD").select_option("openspec")
    plan.locator(".timeline-general .timeline-disclosure > summary").click()
    page.get_by_label("Модель исполнителя").select_option("fixture-executor")
    page.get_by_label("Промпт исполнителя").fill("Сформируй спецификацию.")
    plan.get_by_label("Судья", exact=True).check()
    plan.get_by_label("Решение человека", exact=True).check()
    plan.get_by_label("Модель · Судья", exact=True).select_option("fixture-judge")
    expect(plan.get_by_label("Когда запрашивать решение")).to_have_count(0)
    gate = expand_step(plan, "gate")
    gate.get_by_label("Промпт ревьюера",exact=True).fill("Проверь критерии приёмки.")
    gate.get_by_label("Лимит повторов при отклонении").fill("5")
    close_phase(page,"plan")
    page.locator(".folder-heading").first.hover()
    page.locator(".project-menu-trigger").first.click()
    page.get_by_role("button", name="Задачи", exact=True).click()
    expect(page.get_by_role("heading", name="Карта фаз")).to_have_count(0)
    page.locator(".folder-heading").first.hover()
    page.locator(".project-menu-trigger").first.click()
    page.get_by_role("button", name="Командный центр", exact=True).click()
    expect(page.get_by_role("heading", name="Карта фаз")).to_be_visible()
    page.locator('[data-phase=plan]').locator(".phase-title").click()
    expect(plan.get_by_label("Движок SDD")).to_have_value("openspec")
    close_phase(page,"plan")
    expect(page.locator('[data-lane=plan] [data-step^="reviewer:"]').first).to_have_attribute("data-help", re.compile("Отклонено → повтор · лимит 5"))
    expect(page.locator("[data-lane=plan] [data-step=engine]")).to_have_attribute("data-help", re.compile("OpenSpec"))
    plan = app.settings.get_workflow(tid)["phases"]["plan"]
    assert plan["gate"]["reviewer_models"]["judge"] == "fixture-judge"
    assert plan["model"] == "fixture-executor"
    snapshot = app.settings.prompt_snapshot(pid)["plan"]
    assert snapshot["reviewer"]["text"] == "Проверь критерии приёмки."
    assert snapshot["executor"]["text"] == "Сформируй спецификацию."


def test_approve_explains_final_decision_and_advisory_judges(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    node = page.locator(".graph-node[data-phase=approve]")
    node.locator(".phase-title").click()
    lane = page.locator("[data-lane=approve]")
    lane.get_by_role("switch").click()
    gate = expand_step(lane,"gate")
    judge = lane.get_by_label("Судья", exact=True)
    for checked in (True, False):
        judge.set_checked(checked)
        expect(lane).to_contain_text("Решение человека")
        expect(gate).to_contain_text("одно общее решение")
        expect(lane.get_by_label("Лимит повторов при отклонении")).to_have_count(0)
        expect(lane.get_by_label("Когда запрашивать решение")).to_have_count(0)
        expect(gate.get_by_text("Заключения Pass и Reject",exact=False)).to_have_count(int(checked))


def test_conditional_human_review_is_specific_to_architect_hybrid(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    page.locator(".graph-node[data-phase=architect]").locator(".phase-title").click()
    lane = page.locator("[data-lane=architect]")
    judge = lane.get_by_label("Судья", exact=True)
    human = lane.get_by_label("Решение человека",exact=True)
    judge.check()
    human.check()
    condition = expand_step(lane,"human").get_by_label("Когда запрашивать решение")
    condition.select_option("on_findings")
    judge.uncheck()
    expect(condition).to_have_count(0)
    expect(human).to_be_checked()
    judge.check()
    expect(condition).to_have_value("on_findings")


def test_journal_scopes_actual_requests_and_responses_to_gate_session(graph_browser):
    from uuid import uuid4
    from playwright.sync_api import expect
    from wf_composer.config import factory_preset
    page, app, pid, tid = graph_browser
    def answer(**request):
        gate = "Assess this phase" in request["prompt"]
        text = '{"verdict":"pass","feedback":"Verified <button>"}' if gate else "Plan result"
        return dict(text=text,status="ok",session_id=str(uuid4()),input_tokens=27,output_tokens=3)
    app.engine.runner = answer
    cfg = factory_preset("fast")
    for key, phase in cfg["phases"].items():
        phase["enabled"] = key == "plan"
    cfg["phases"]["plan"]["gate"].update(mode="agent",reviewers=["security","correctness"])
    app.engine.start(tid,cfg)
    page.reload()
    expect(page.locator(".mon-meta")).to_contain_text("Завершён",timeout=12000)
    page.get_by_role("button", name="Logs", exact=True).click()
    log = page.locator(".mon-live-log")
    expect(log.locator(".journal-call")).to_have_count(3)
    log.get_by_label("Этап журнала").select_option("gate")
    expect(log.locator(".journal-call")).to_have_count(2)
    log.get_by_role("button",name="Сессия 2 · новая").click()
    expect(log.locator(".journal-call")).to_have_count(1)
    expect(log).to_contain_text("Проверка результата · Безопасность")
    log.get_by_text("Запрос и ответ",exact=True).click()
    log.get_by_role("button",name="Текст запроса").click()
    expect(log.locator(".journal-body pre")).to_contain_text("Assess this phase output as security")
    log.get_by_role("button",name="Ответ",exact=True).click()
    expect(log.locator(".journal-body pre")).to_contain_text("Verified <button>")
    expect(log.locator(".journal-body button")).to_have_count(0)
    log.get_by_role("button",name="Сбросить").click()
    expect(log.locator(".journal-call")).to_have_count(3)
    log.get_by_role("button",name="Task Journal").click()
    expect(log.locator('.task-entry[data-section="attempts"]').first).to_be_visible()
    expect(log.get_by_label("Story журнала")).to_be_hidden()
    log.get_by_label("Раздел журнала").select_option("artifacts")
    artifact=log.locator(".task-entry").filter(has_text="plan.md").first
    artifact.locator("summary").click()
    expect(artifact.locator(".talk-text")).to_contain_text("Plan result")
    log.get_by_role("button",name="Ход запуска").click()
    expect(page.locator(".mon-trace")).to_have_count(0)
    expect(page.locator(".mon-graph")).to_be_hidden()
    log.get_by_label("Фаза журнала").select_option("plan")
    page.get_by_role("button", name="Results", exact=True).click()
    expect(log).to_be_hidden()
    expect(page.locator(".run-reports .report-reading")).to_contain_text("Plan result")
    page.get_by_role("button",name="Исходник").click()
    expect(page.locator(".mon-report pre")).to_contain_text("## Исполнение")
    page.get_by_role("button",name="Расход по задаче").click()
    expect(page.get_by_label("Область",exact=True)).to_have_value(tid)


def choose_preset(page, source):
    page.get_by_role("button", name="Шаблоны", exact=True).click()
    page.locator(f'[data-source="{source}"]').click()
    page.get_by_role("button", name="Применить к задаче").click()


def test_graph_template_is_independent_and_survives_reload(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, tid = graph_browser
    choose_preset(page, "p/deep")
    picker = page.get_by_role("button", name="Шаблоны", exact=True)
    picker.click()
    page.locator(".preset-save summary").click()
    page.get_by_label("Название шаблона").fill("Проверка <UI>")
    page.get_by_role("button", name="Сохранить шаблон").click()
    template = page.locator('[data-source="t/Проверка <UI>"]')
    expect(template).to_have_attribute("aria-pressed", "true")
    picker.click()
    page.locator('[data-phase=build]').locator(".phase-title").click()
    page.get_by_role("switch", name="Фаза Build").click()
    close_phase(page,"build")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    page.reload()
    expect(page.locator('[data-phase=verify]')).to_contain_text("Пропуск · Build выключен")
    assert app.settings.get_template(pid, "Проверка <UI>")["phases"]["build"]["enabled"]
    assert not app.settings.get_workflow(tid)["phases"]["build"]["enabled"]
    picker.click()
    template.click()
    expect(page.locator(".preset-preview [data-lane=build]")).to_be_visible()
    expect(page.locator(".preset-preview [data-station=build]")).to_be_visible()
    page.get_by_role("button", name="Отмена", exact=True).click()
    expect(page.locator("[data-lane=build]")).to_have_count(0)
    expect(page.locator("[data-station=build]")).to_have_count(0)
    assert not app.settings.get_workflow(tid)["phases"]["build"]["enabled"]
    choose_preset(page, "t/Проверка <UI>")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    assert app.settings.get_workflow(tid)["preset_name"] == "Шаблон · Проверка <UI>"


def test_new_task_previews_project_template_ignores_stale_response(graph_browser):
    from playwright.sync_api import expect
    from wf_composer.config import factory_preset

    page, app, pid, _ = graph_browser
    app.settings.save_template(pid, "Проект", factory_preset("deep"))
    page.locator(".folder-heading").first.hover()
    page.locator(".folder-heading [aria-haspopup=dialog]").first.click()
    page.get_by_label("Название", exact=True).fill("Проверить шаблоны")
    page.get_by_role("button", name="Создать задачу", exact=True).click()
    template = page.locator('[data-source="t/Проект"]')
    expect(template).to_be_visible()
    delayed = []
    page.route("**/api/templates?*&name=*", lambda route: delayed.append(route), times=1)
    with page.expect_request("**/api/templates?*&name=*"):
        template.click()
    expect(page.get_by_role("button", name="Применить к задаче")).to_be_disabled()
    page.locator('[data-source="p/review"]').click()
    with page.expect_response("**/api/templates?*&name=*"):
        delayed[0].continue_()
    expect(page.locator(".workflow-lane")).to_have_count(1)
    expect(page.locator(".preset-preview [data-lane=review]")).to_be_visible()
    template.click()
    expect(page.locator(".preset-preview [data-lane=test_first]")).to_be_visible()
    page.get_by_role("button", name="Применить к задаче").click()
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    page.reload()
    expect(page.locator("[data-phase=test_first] .phase-title")).to_be_visible()
    expect(page.locator(".preset-gallery")).to_be_hidden()
    assert app.settings.get_workflow(page.locator(".task-id").text_content())["preset_name"] == "Шаблон · Проект"


def test_latest_edit_while_previous_save_in_flight(graph_browser, monkeypatch):
    from threading import Event
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    gate = Event()
    started = Event()
    save_workflow = app.settings.save_workflow
    received = []

    def delayed(task_id, config):
        received.append(config["phases"]["plan"]["settings"]["engine"])
        if len(received) == 1:
            started.set()
            assert gate.wait(8)
        return save_workflow(task_id, config)

    monkeypatch.setattr(app.settings, "save_workflow", delayed)
    page.locator('[data-phase=plan]').locator(".phase-title").click()
    engine = expand_step(page.locator("[data-lane=plan]"),"engine").get_by_label("Движок SDD")
    engine.select_option("openspec")
    page.locator(".phase-close").click()
    assert started.wait(5)
    try:
        engine.select_option("speckit")
    finally:
        gate.set()
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    assert received == ["openspec", "speckit"]
    assert app.settings.get_workflow(tid)["phases"]["plan"]["settings"]["engine"] == "speckit"

def test_mobile_map_opens_one_phase_dialog_without_moving_inspector(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    page.goto(page.url + "&panel=config")
    page.reload()
    expect(page.locator(".mon-inspector-tabs [role=tab]")).to_have_text(["Live Log", "Diff", "Browser"])
    expect(page.locator(".mon-command-inspector")).to_be_hidden()
    page.get_by_role("button", name="Logs", exact=True).click()
    expect(page.get_by_role("tab", name="Live Log")).to_have_attribute("aria-selected", "true")
    page.locator(".desktop-tab[data-view=graph]").click()
    page.set_viewport_size({"width": 390, "height": 844})
    verify = page.locator(".graph-node[data-phase=verify]")
    control = page.locator("[data-lane=verify] .lane-content [data-step]").first
    control.click()
    dialog = page.get_by_role("dialog", name="Настройки Verify")
    expect(dialog).to_be_in_viewport()
    expect(dialog.locator("[data-editing]")).to_have_count(1)
    expect(dialog.locator("[data-target]")).to_be_visible()
    expect(dialog.locator(".phase-context-toggle")).to_have_attribute("aria-expanded", "false")
    dialog.locator(".phase-context-toggle").click()
    expect(dialog.locator(".phase-side")).to_be_in_viewport()
    assert dialog.locator(".phase-dialog-scroll").evaluate("el => el.scrollWidth <= el.clientWidth && el.clientWidth < innerWidth")
    assert dialog.evaluate("""modal => {
        const tab = modal.querySelector('.phase-context-toggle').getBoundingClientRect();
        return tab.right <= innerWidth && tab.height > tab.width && Math.abs(tab.left - modal.getBoundingClientRect().right) <= 1;
    }""")
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(control).to_be_focused()
    expect(verify).to_be_in_viewport()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def assert_map_geometry(page):
    # Return arrows must connect the actual step and its target, including after zoom.
    page.wait_for_function("""() => {
      const route = document.querySelector('.workflow-route');
      const sources = [...route.querySelectorAll('[data-return-to]')];
      const paths = [...document.querySelectorAll('.workflow-returns > path')];
      const steps = [...route.querySelectorAll('.lane-content [data-step]')];
      const grid = getComputedStyle(route).display === "grid";
      const first = [...route.querySelectorAll(".lane-content [data-step]:first-child")];
      if (grid && first.some((step,i)=>i && Math.abs(step.getBoundingClientRect().top -
            first[i-1].getBoundingClientRect().bottom - 6 * parseFloat(getComputedStyle(route.closest(".workflow-canvas")).zoom || 1)) > 1)) return false;
      if (steps.some((step,i)=>i && (!grid || step.previousElementSibling) &&
            step.getBoundingClientRect().top <= steps[i-1].getBoundingClientRect().bottom)) return false;
      return sources.length === paths.length && paths.every((path, i) => {
        const source = sources[i], from = source.getBoundingClientRect();
        const to = route.querySelector('[data-lane="'+source.dataset.returnTo+'"] li:not([data-active=false])').getBoundingClientRect();
        const transform = path.getScreenCTM();
        const start = path.getPointAtLength(0).matrixTransform(transform);
        const end = path.getPointAtLength(path.getTotalLength()).matrixTransform(transform);
        if (!path.hasAttribute('marker-end') || Math.abs(end.x-to.left) >= 1 ||
            end.y < to.top || end.y > to.bottom || end.y >= start.y) return false;
        const exit = path.getPointAtLength(1).matrixTransform(transform);
        if (Math.abs(start.x-from.left) >= 1 || Math.abs(start.y-(from.top+from.height/2)) >= 1 ||
            exit.x >= start.x || Math.abs(exit.y-start.y) >= 1) return false;
        if (source.dataset.returnKind === 'defect') {
          const rects = steps.map(step=>step.getBoundingClientRect());
          let y = start.y;
          for(let offset=2;offset<path.getTotalLength();offset+=2) {
            const point=path.getPointAtLength(offset).matrixTransform(transform);
            if (point.y > y + .5 || rects.some(r=>point.x>r.left+.5 && point.x<r.right-.5 &&
               point.y>r.top+.5 && point.y<r.bottom-.5)) return false;
            y=point.y;
          }
          return Math.abs(path.getBoundingClientRect().bottom-start.y) < 1;
        }
        return true;
      });
    }""")


def assert_return_geometry(page):
    # Each cross-phase route starts on the side and can only move left and up
    # until its arrowhead enters the destination.
    page.wait_for_function("""() => {
      const steps=[...document.querySelectorAll('.workflow-route .lane-content [data-step]')];
      const rects=steps.map(s=>s.getBoundingClientRect());
      return [...document.querySelectorAll('.return-link')].every(g=>{
        const path=g.firstElementChild, matrix=path.getScreenCTM();
        const point=length=>path.getPointAtLength(length).matrixTransform(matrix);
        const first=point(0), last=point(path.getTotalLength());
        const source={verify:'verify_analysis',review:'verdict',build:'reviewer:judge',approve:'human'}[g.dataset.from];
        const from=document.querySelector('[data-lane="'+g.dataset.from+'"] [data-step="'+source+'"]').getBoundingClientRect();
        const to=document.querySelector('[data-lane="'+g.dataset.to+'"] [data-step]').getBoundingClientRect();
        if (Math.abs(first.x-from.left)>1 || Math.abs(first.y-(from.top+from.height/2))>1 ||
            point(1).x>=first.x || Math.abs(last.x-to.left)>1 || last.y<to.top || last.y>to.bottom) return false;
        let y=first.y;
        for (let i=2;i<path.getTotalLength();i+=2) {
          const p=point(i);
          if(p.y>y+.5 || rects.some(r=>p.x>r.left+.5 && p.x<r.right-.5 && p.y>r.top+.5 && p.y<r.bottom-.5)) return false;
          y=p.y;
        }
        return true;
      });
    }""")


def test_component_help_on_hover_keyboard_scroll_and_small_screen(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    diagram = page.locator(".workflow-diagram")
    tooltip = page.get_by_role("tooltip")
    glossary = diagram.locator('[data-step="use_glossary"]')
    glossary.hover()
    expect(tooltip).to_contain_text("глоссария проекта")
    expect(glossary).to_have_attribute("aria-describedby", tooltip.get_attribute("id"))
    page.keyboard.press("Escape")
    expect(tooltip).to_have_count(0)
    assert glossary.get_attribute("aria-describedby") is None

    review = edit_phase(page, "review")
    role = review.locator('[data-step="role:security"]')
    role.hover()
    expect(tooltip).to_contain_text("ревью изменений Story")
    page.mouse.move(1, 1)
    expect(tooltip).to_have_count(0)
    reviewer = review.locator('[data-step="reviewer:security"]')
    reviewer.hover()
    expect(tooltip).to_contain_text("проверке результата фазы")
    page.locator(".phase-dialog-scroll").evaluate("el => el.scrollTop += el.scrollTop ? -1 : 1")
    expect(tooltip).to_have_count(0)
    page.mouse.move(1, 1)
    review.get_by_label("Судья", exact=True).focus()
    page.keyboard.press("Tab")
    field = reviewer.get_by_role("checkbox")
    expect(field).to_be_focused()
    expect(tooltip).to_contain_text("риски для безопасности")
    expect(field).to_have_attribute("aria-describedby", tooltip.get_attribute("id"))
    page.locator(".phase-close").focus()
    expect(tooltip).to_have_count(0)
    for width in (360, 1280):
        page.set_viewport_size({"width":width, "height":820})
        role.hover()
        expect(tooltip).to_be_visible()
        assert tooltip.evaluate("""tip => {
            const b = tip.getBoundingClientRect();
            return b.left >= 0 && b.top >= 0 && b.right <= innerWidth && b.bottom <= innerHeight;
        }""")
        page.mouse.move(1, 1)
    close_phase(page, "review")
    expect(tooltip).to_have_count(0)


def test_timeline_editor_preserves_step_offsets_order_and_stage_boundaries(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    plan = page.locator("[data-lane=plan]")

    def positions(width):
        page.set_viewport_size({"width": width, "height": 900})
        lane = editor if editor.count() else plan
        assert lane.locator(".workflow-steps > li").evaluate_all("""steps => {
            const boxes = steps.map(step => step.getBoundingClientRect());
            return boxes.every((box, i) => box.width > 0 && (!i || box.top >= boxes[i - 1].bottom));
        }""")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert_map_geometry(page)
        return lane.evaluate("""lane => {
            const column = lane.querySelector('.workflow-steps > li').getBoundingClientRect();
            const steps = [...lane.querySelectorAll('.workflow-steps > li')];
            const origin = steps[0].getBoundingClientRect().left;
            return Object.fromEntries(steps.map(step => {
                const box = step.getBoundingClientRect();
                return [step.dataset.step, (box.left - origin) / column.width];
            }));
        }""")

    editor = edit_phase(page, "plan")
    expect(editor.get_by_label("Режим проверки")).to_have_count(0)
    editor.get_by_label("Судья", exact=True).check()
    editor.get_by_label("Решение человека", exact=True).check()
    expand_step(editor, "decomposition_mode").get_by_label("Декомпозиция", exact=True).select_option("auto")
    editing = {}
    for width in (390, 1280):
        offsets = editing[width] = positions(width)
        assert offsets["engine"] < offsets["gate"] < offsets["reviewer:judge"] < offsets["human"] < offsets["decomposition_mode"]
        expect(editor.locator(".timeline-stage-title")).to_have_text(
            ["Проверка результата", "Разбиение задачи"])
        assert editor.evaluate("""lane => {
            const groups = [...lane.querySelectorAll('.timeline-group')];
            const enabled = lane.querySelectorAll('[data-step][data-active=true]');
            const fills = new Set([...enabled].map(step=>getComputedStyle(step).backgroundColor));
            const accents = new Set(groups.slice(1).map(group=>getComputedStyle(group.querySelector("h5"),"::before").backgroundColor));
            return fills.size===1 && accents.size===2 && groups.length === 3 && groups.every((group, i) => {
                const box = group.getBoundingClientRect();
                const title = group.querySelector('h5');
                return (i === 0 ? !title : !!title) && getComputedStyle(group).boxShadow === 'none'
                    && (!i || box.top >= groups[i - 1].getBoundingClientRect().bottom + 10)
                    && [...group.querySelectorAll('[data-step]')].every(step => {
                        const bounds = step.getBoundingClientRect();
                        return bounds.top >= (title || group.querySelector(".timeline-general")).getBoundingClientRect().bottom && bounds.bottom <= box.bottom
                            && bounds.left >= box.left && bounds.right <= box.right;
                    });
            });
        }""")
    close_phase(page, "plan")
    for width in (390, 1280):
        saved = positions(width)
        assert saved["engine"] < saved["reviewer:judge"] < saved["human"] < saved["decomposition_mode"] < saved["decomposition_approval"]
        assert list(saved.values()) == sorted(set(saved.values()))

    build = edit_phase(page, "build")
    expand_step(build, "implementation").get_by_label("Лимит исправлений Build").fill("0")
    close_phase(page, 'build')
    expect(page.locator('.workflow-steps [data-return-kind="defect"]')).to_have_count(0)
    positions(1280)


def test_single_full_width_map_without_phase_panel(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    chart = page.locator(".graph-map")
    timeline = chart.locator(".timeline-viewport")
    expect(page.locator(".phase-settings-panel, .pipeline-viewport")).to_have_count(0)
    expect(page.get_by_role("heading", name="Настройка фаз")).to_have_count(0)
    expect(chart.locator("[data-edit-phase]")).to_have_count(0)
    for width in (390, 1280):
        page.set_viewport_size({"width": width, "height": 900})
        assert abs(chart.bounding_box()["width"] - timeline.bounding_box()["width"]) <= 2
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    collapsed_height = timeline.bounding_box()["height"]
    step = chart.locator('.lane-content [data-step="role:correctness"]')
    step.press("Enter")
    dialog = page.get_by_role("dialog", name="Настройки Review")
    editor = dialog.locator(".phase-form")
    expect(editor.locator('[data-target]')).to_have_attribute("data-step","role:correctness")
    expect(editor.locator('[data-target] details').first).to_have_attribute("open", "")
    expect(editor.locator('[data-active=false][data-step]').first).to_be_visible()
    expect(editor.locator(".phase-side")).to_be_hidden()
    editor.locator(".phase-context-toggle").click()
    expect(editor.locator(".phase-output")).to_contain_text("review.json")
    expect(editor.locator(".assembly-row").first).to_be_visible()
    expand_step(editor, "gate")
    expect(editor.get_by_label("Промпт ревьюера", exact=True)).to_be_visible()
    assert timeline.bounding_box()["height"] == pytest.approx(collapsed_height, abs=1)
    scroller = dialog.locator(".phase-dialog-scroll")
    assert scroller.evaluate("""modal => {
        const bounds = selector => modal.querySelector(selector).getBoundingClientRect();
        return modal.scrollHeight > modal.clientHeight &&
            Math.abs(bounds('.phase-side').top - bounds('.timeline-editor').top) < 1;
    }""")
    scroller.evaluate("el => el.scrollTop = el.scrollHeight")
    expect(dialog.locator(".phase-context-toggle")).to_be_in_viewport()
    expect(dialog.locator(".phase-close")).to_be_in_viewport()
    page.mouse.click(1,1)
    expect(dialog).to_have_count(0)
    expect(step).to_be_focused()
    step.click()
    expect(editor.locator(".phase-side")).to_be_hidden()
    close_phase(page, "review")
    assert_map_geometry(page)
    choose_preset(page, "p/deep")
    for width in (390, 1280):
        page.set_viewport_size({"width":width, "height":700})
        assert timeline.evaluate("el => el.scrollHeight === el.clientHeight")
        assert_map_geometry(page)


def test_plan_fields_commit_and_launch_options(graph_browser):
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    plan = edit_phase(page, "plan")
    expand_step(plan, "decomposition_mode")
    expand_step(plan, "engine")
    mode = plan.get_by_label("Декомпозиция", exact=True)
    engine = plan.get_by_label("Движок SDD", exact=True)
    expect(mode).to_have_value("existing")
    mode.select_option("auto")
    close_phase(page, "plan")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    assert app.settings.get_workflow(tid)["phases"]["plan"]["settings"]["auto_slice"]
    edit_phase(page, "plan")
    mode.select_option("manual")
    expect(mode).to_have_value("manual")
    engine.select_option("openspec")
    expect(engine).to_have_value("openspec")
    engine.select_option("speckit")
    expect(engine).to_have_value("speckit")
    plan.get_by_role("button", name="Открыть Epic и Story").click()
    expect(page.get_by_role("button", name="К списку Story")).to_be_focused()
    page.locator(".desktop-tab[data-view=graph]").click()
    commit = page.get_by_role("button", name="Commit · автокоммит")
    expect(commit).to_have_attribute("aria-pressed", "false")
    commit.focus()
    commit.press("Space")
    expect(commit).to_have_attribute("aria-pressed", "true")
    expect(commit).to_contain_text("✓")
    assert "после успешного завершения" in commit.get_attribute("title")
    page.get_by_role("button", name="Запустить задачу").click()
    merge = page.get_by_label("Слить изменения в базовую ветку после автокоммита")
    expect(merge).to_be_visible()
    expect(merge).not_to_be_checked()
    page.get_by_role("button", name="Отмена", exact=True).click()
    set_phase_enabled(page, "build", False)
    expect(commit).to_be_disabled()
    expect(commit).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="Запустить задачу").click()
    expect(merge).to_have_count(0)
    page.get_by_role("button", name="Отмена", exact=True).click()
    page.reload()
    edit_phase(page, "plan")
    expect(mode).to_have_value("manual")
    expect(engine).to_have_value("speckit")
    saved = app.settings.get_workflow(tid)
    assert saved["completion"]["auto_commit"] and not saved["phases"]["plan"]["settings"]["auto_slice"]
    expect(commit).to_have_attribute("aria-pressed", "true")
    close_phase(page,"plan")
    expect(page.locator(".command-telemetry")).to_be_hidden()
    page.get_by_role("button", name="Сведения о задаче").click()
    expect(page.locator(".command-telemetry")).to_be_visible()
    expect(page.locator(".command-telemetry .metric")).to_have_count(3)
    page.keyboard.press("Escape")
    expect(page.locator(".command-telemetry")).to_be_hidden()


def test_inline_switch_updates_saved_graph_and_build_dependants(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    set_phase_enabled(page, "build", False)
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    page.reload()
    build = edit_phase(page, "build")
    expect(build.get_by_role("switch")).not_to_be_checked()
    expect(build.get_by_role("switch")).to_have_text("Выключена")
    verify = edit_phase(page, "verify")
    expect(verify.get_by_role("switch")).to_be_disabled()
    expect(verify.get_by_role("switch")).to_have_text("Нужен Build")
    set_phase_enabled(page, "build", True)
    verify = edit_phase(page, "verify")
    expect(verify.get_by_role("switch")).to_be_enabled()
    expect(verify.get_by_role("switch")).to_be_checked()


def test_review_only_preset_runs_read_only_and_displays_findings(graph_browser):
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    calls = []

    def runner(**request):
        calls.append(request)
        return {"status":"ok", "text":json.dumps({"verdict":"reject", "feedback":"app.py:8 · пропущена проверка"})}

    app.engine.runner = runner
    choose_preset(page, "p/review")
    expect(page.locator(".workflow-lane")).to_have_count(1)
    expect(page.locator("[data-phase=review]")).to_have_attribute("data-selected","true")
    review = page.locator("[data-lane=review]")
    expect(review.locator("[data-step=verdict]")).to_have_attribute("data-help", re.compile("Замечания → отчёт"))
    expect(page.locator(".graph-map [data-phase=review] .phase-title")).to_have_attribute("title", re.compile("в режиме чтения"))
    expect(page.locator(".workflow-returns > path")).to_have_count(0)
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    page.reload()
    expect(page.locator(".workflow-lane")).to_have_count(1)
    assert app.settings.get_workflow(tid)["preset_name"] == "review"
    editor = edit_phase(page, "review")
    expect(editor.get_by_role("switch")).to_be_enabled()
    expect(editor.get_by_role("switch")).to_be_checked()
    page.locator(".phase-context-toggle").click()
    panel = page.get_by_role("complementary", name="Контекст перехода")
    panel.get_by_role("button", name="Текст запроса").click()
    expect(panel.locator(".request-content pre")).to_contain_text("Review the existing project")
    expect(panel.locator(".request-content pre")).not_to_contain_text("Current story:")
    assert not calls
    expect(editor.locator('[data-step=thresholds]')).to_have_count(0)
    expect(editor.locator('[data-step="role:correctness"]')).to_have_attribute(
        'data-help', 'При ревью проекта агент проверяет логику, граничные случаи и соответствие требованиям.')
    close_phase(page, "review")
    set_phase_enabled(page, "review", False)
    expect(review).to_have_count(0)
    set_phase_enabled(page, "review", True)
    assert not app.settings.get_workflow(tid)["phases"]["build"]["enabled"]
    branches = []
    page.on("request", lambda r: branches.append(r.url) if r.url.endswith("/branches") else None)
    page.get_by_role("button", name="Запустить задачу").click()
    expect(page.get_by_text("Review проверит текущие файлы проекта.", exact=False)).to_be_visible()
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/runs")) as launch:
        page.get_by_role("button", name="Запустить", exact=True).click()
    rid = launch.value.json()["run_id"]
    expect(page.locator(".mon-meta")).to_contain_text("Завершён", timeout=15000)
    expect(page.locator("[data-phase=review]")).to_have_attribute("data-state","past")
    page.get_by_role("button", name="Results", exact=True).click()
    page.get_by_role("button", name="Открыть отчёт").click()
    expect(page.locator(".mon-report")).to_contain_text("app.py:8 · пропущена проверка")
    assert not branches
    assert len(calls) == 1 and not calls[0]["writable"]
    assert app.engine.state(rid)["worktree_count"] == 0


def test_map_shared_reviewer_settings_and_conditional_gate_fields(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, tid = graph_browser
    arch = edit_phase(page, "architect")
    arch.get_by_role("switch").click()
    expect(arch.get_by_label("Режим проверки")).to_have_count(0)
    agent = arch.get_by_label("Судья", exact=True)
    human = arch.get_by_label("Решение человека", exact=True)
    agent.check()
    gate = expand_step(arch, "gate")
    expect(gate.get_by_label("Общая модель ревьюеров")).to_be_visible()
    expect(arch.get_by_label("Когда запрашивать решение")).to_have_count(0)
    human.check()
    agent.uncheck()
    expect(gate.get_by_label("Общая модель ревьюеров")).to_have_count(0)
    expect(gate.get_by_label("Лимит повторов при отклонении")).to_be_visible()
    expect(arch.get_by_label("Когда запрашивать решение")).to_have_count(0)
    agent.check()
    expect(arch.get_by_label("Когда запрашивать решение")).to_have_count(1)
    gate.get_by_label("Общая модель ревьюеров").select_option("fixture-executor")
    gate.get_by_label("Промпт ревьюера", exact=True).fill("Проверь проектное решение.")
    expand_step(arch, "human").get_by_label("Когда запрашивать решение").select_option("on_findings")
    judge = arch.locator('[data-step="reviewer:judge"]')
    judge.get_by_label("Модель · Судья").select_option("fixture-judge")
    gate.get_by_label("Лимит повторов при отклонении").fill("4")
    expect(arch.get_by_label("Когда запрашивать решение")).to_have_value("on_findings")
    expect(gate.get_by_label("Лимит повторов при отклонении")).to_have_value("4")
    expect(gate.get_by_label("Общая модель ревьюеров")).to_have_value("fixture-executor")
    expect(gate.get_by_label("Промпт ревьюера", exact=True)).to_have_value("Проверь проектное решение.")
    review = edit_phase(page, "review")
    expand_step(review, "thresholds").get_by_label("Дублирование, %").fill("12")
    gate = expand_step(review, "gate")
    expect(review.get_by_label("Режим проверки")).to_have_count(0)
    expect(review.get_by_label("Судья", exact=True)).not_to_be_checked()
    expect(review.get_by_label("Решение человека", exact=True)).not_to_be_checked()
    gate.get_by_label("Промпт ревьюера", exact=True).fill("Проверь код.")
    gate.get_by_label("Общая модель ревьюеров").select_option("fixture-judge")
    approve = edit_phase(page, "approve")
    approve.get_by_role("switch").click()
    condition = expand_step(approve, "condition")
    trigger = condition.get_by_label("Затронут DDD Core", exact=True)
    expect(trigger).to_have_count(0)
    condition.get_by_label("Участие человека").select_option("any_trigger")
    trigger.check()
    expect(trigger).to_be_checked()
    gate = expand_step(approve, "gate")
    expect(approve.get_by_label("Режим проверки")).to_have_count(0)
    expect(gate.get_by_label("Общая модель ревьюеров")).to_have_count(0)
    approve.get_by_label("Судья", exact=True).check()
    expect(gate.get_by_label("Общая модель ревьюеров")).to_be_visible()
    expect(gate.get_by_label("Лимит повторов при отклонении")).to_have_count(0)
    expect(gate).to_contain_text("рекомендации")
    expect(approve.locator('[data-step="human"]')).to_have_text("Решение при эскалации")
    close_phase(page, "approve")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    phases = app.settings.get_workflow(tid)["phases"]
    assert phases["architect"]["gate"]["reviewer_models"]["judge"] == "fixture-judge"
    assert phases["architect"]["gate"]["model"] == "fixture-executor"
    assert phases["review"]["settings"]["thresholds"]["duplication"] == 12
    assert phases["review"]["gate"]["model"] == "fixture-judge"
    assert phases["approve"]["settings"]["triggers"] == ["ddd_core"]
    assert phases["approve"]["gate"]["mode"] == "agent"
    assert phases["architect"]["gate"]["mode"] == "hybrid"
    assert phases["review"]["gate"]["mode"] == "off"
    prompts = app.settings.prompt_snapshot(pid)
    assert prompts["architect"]["reviewer"]["text"] == "Проверь проектное решение."
    assert prompts["review"]["reviewer"]["text"] == "Проверь код."
    page.reload()
    gate = expand_step(edit_phase(page, "review"), "gate")
    expect(gate.get_by_label("Общая модель ревьюеров")).to_have_value("fixture-judge")
    expect(gate.get_by_label("Промпт ревьюера", exact=True)).to_have_value("Проверь код.")


def test_map_keyboard_steps_model_gate_and_responsive_layout(graph_browser):
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    enrich = page.locator('[data-phase=enrich] .phase-title')
    enrich.focus()
    enrich.press("l")
    architect = page.locator('[data-phase=architect] .phase-title')
    expect(architect).to_be_focused()
    architect.press("Space")
    expect(page.locator("[data-lane=architect]")).to_have_count(1)
    architect.press("Space")
    expect(page.locator("[data-lane=architect]")).to_have_count(0)
    architect.press("ArrowLeft")
    enrich.press("j")
    editor = page.locator("[data-lane=enrich][data-editing]")
    step = editor.get_by_label("Глоссарий", exact=True)
    expect(step).to_be_focused()
    before = step.is_checked()
    step.press("Space")
    expect(step).to_be_checked(checked=not before)
    step.press("k")
    expect(editor.locator(".phase-close")).to_be_focused()
    page.keyboard.press("Escape")
    expect(enrich).to_be_focused()
    enrich.press("g")
    expect(editor.get_by_label("Судья", exact=True)).to_be_checked()
    editor.get_by_label("Модель исполнителя").select_option("fixture-judge")
    close_phase(page, "enrich")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    phase = app.settings.get_workflow(tid)["phases"]["enrich"]
    assert phase["model"] == "fixture-judge" and phase["gate"]["mode"] == "agent"
    assert phase["settings"]["use_glossary"] != before
    viewport = page.locator(".timeline-viewport")
    for width in (360, 768, 1100):
        page.set_viewport_size({"width": width, "height": 840})
        viewport_width, content_width = viewport.evaluate("node => [node.clientWidth, node.scrollWidth]")
        assert content_width <= viewport_width, (width, content_width, viewport_width)
        assert_map_geometry(page)
    viewport.dispatch_event("wheel", {"ctrlKey": True, "deltaY": -60})
    reset = page.get_by_role("button", name="Сбросить масштаб карты")
    expect(reset).to_have_text("110%")
    assert viewport.evaluate("el => el.scrollWidth > el.clientWidth && el.scrollHeight === el.clientHeight")
    assert_map_geometry(page)
    reset.click()
    expect(reset).to_be_hidden()
    assert viewport.locator(".workflow-canvas").evaluate("el => el.style.zoom") == "1"
    assert_map_geometry(page)


def test_map_colors_passed_steps_for_current_story_only(graph_browser):
    from playwright.sync_api import expect
    from wf_composer.config import factory_preset
    page, _, _, _ = graph_browser
    page.evaluate("""async config => {
      const {mountGraph} = await import('/static/graph.js');
      const host = document.createElement('section');
      document.body.replaceChildren(host);
      Object.assign(config.phases.build.gate, {mode:"agent",reviewers:["judge","security"]});
      config.phases.verify.settings.checks=["test","lint"];
      const run={phase:"build",story_id:"S1",status:"running",stories:[{id:"S1"},{id:"S2"}]};
      const graph=mountGraph(host,{config,run});
      const past=[{kind:"phase_completed",phase:"plan",story_id:null},
                  {kind:"call_started",phase:"build",story_id:"S1",call:{stage:"classification"}}];
      const finished=[...past,{kind:"phase_completed",phase:"build",story_id:"S1"}];
      window.progress=(changes,events=finished)=>graph.updateRun({...run,...changes},events);
      window.progress({map_progress:{stage:"gate",reviewer:"security"}},past);
    }""", factory_preset("fast"))
    build = page.locator('[data-lane="build"]')
    def passed(lane):
        return lane.locator('[data-step][data-progress=passed]').evaluate_all("els=>els.map(e=>e.dataset.step)")
    assert passed(build) == ["implementation","classification","reviewer:judge"]
    assert passed(page.locator('[data-lane="plan"]'))[0] == "engine"
    def color(step):
        return build.locator('[data-step="'+step+'"]').evaluate("el=>getComputedStyle(el).backgroundColor")
    green = color("implementation")
    assert green != color("reviewer:security")
    page.evaluate("""progress({phase:'verify',status:'waiting',map_progress:{check:'lint'}})""")
    expect(build.locator(".phase-count")).to_have_text("1/2")
    expect(build.get_by_role("progressbar")).to_have_attribute("aria-valuenow", "1")
    expect(build.locator("h4")).not_to_have_attribute("data-progress","passed")
    assert color("reviewer:security") == green
    assert passed(page.locator('[data-lane="verify"]')) == ["check:test"]
    page.evaluate("""progress({phase:'verify',map_progress:{stage:'verify_scope'}})""")
    expect(page.locator('[data-lane="verify"] [data-run-state="running"]')).to_have_attribute("data-step","verify_scope")
    page.evaluate("""progress({phase:'verify',map_progress:{stage:'verify_scope',check:'test'}},
        [{kind:'call_started',phase:'verify',story_id:'S1',call:{stage:'verify_scope'}}])""")
    assert passed(page.locator('[data-lane="verify"]')) == ["verify_scope"]
    expect(page.locator('[data-lane="verify"] [data-run-state="running"]')).to_have_attribute("data-step","check:test")
    page.evaluate("""progress({phase:'verify',map_progress:{check:'lint',failed_checks:['test']}})""")
    assert passed(page.locator('[data-lane="verify"]')) == []
    page.evaluate("progress({phase:'verify',story_id:'S2',map_progress:{check:'test'}})")
    assert passed(build) == []
    assert color("implementation") != green
    expect(build.locator(".phase-count")).to_have_text("1/2")
    page.evaluate("progress({map_progress:{stage:'revision',return_from:'verify'}})")
    assert passed(build) == []


def test_phase_meter_retains_unique_story_visits_after_review_return(graph_browser):
    from playwright.sync_api import expect
    from wf_composer.config import factory_preset
    page, _, _, _ = graph_browser
    page.evaluate("""async config => {
      const {mountGraph} = await import('/static/graph.js');
      const host = document.createElement('section');
      document.body.replaceChildren(host);
      config.phases.test_first.enabled=true;
      config.phases.test_first.settings.cfg=true;
      const run={phase:"review",story_id:"S1",status:"running",
        stories:Array.from({length:16},(_,i)=>({id:"S"+(i+1)}))};
      const graph=mountGraph(host,{config,run});
      window.countPassed=(n,reject=false)=>{
        const events=[{kind:"phase_completed",phase:"plan",story_id:null}];
        for(let i=1;i<=n;i++) for(const phase of ["test_first","build","verify","verify"])
          events.push({kind:"phase_completed",phase,story_id:"S"+i});
        if(reject) events.push({kind:"phase_rejected",phase:"review",story_id:"S1"},
          {kind:"transition",phase:"build",story_id:"S1"});
        graph.updateRun({...run,phase:reject?"build":"review"},events);
      };
      countPassed(1);
    }""", factory_preset("fast"))
    expect(page.locator('[data-lane="plan"] h4')).to_have_attribute("data-progress","passed")
    expect(page.locator('[data-lane="plan"] .phase-meter')).to_have_count(0)
    def ratio(phase):
        return page.locator('[data-lane="'+phase+'"] .phase-meter').evaluate(
            """el=>parseFloat(getComputedStyle(el,"::before").width)/el.getBoundingClientRect().width""")
    for n in (1,2,16):
        page.evaluate("countPassed("+str(n)+")")
        assert abs(ratio("test_first")-n/16)<0.001
        assert abs(ratio("verify")-n/16)<0.001
        assert abs(ratio("build")-n/16)<0.001
        assert ratio("review")==0
    page.evaluate("countPassed(2,true)")
    assert abs(ratio("verify")-2/16)<0.001
    assert abs(ratio("build")-2/16)<0.001
    expect(page.locator('[data-lane="build"] .phase-status')).to_have_text("Повтор · S1")
    expect(page.locator('[data-lane="verify"] [data-step][data-progress="passed"]')).to_have_count(0)
    assert abs(ratio("test_first")-2/16)<0.001
    expect(page.locator('[data-lane="test_first"] .phase-count')).to_have_text("2/16")


def test_run_map_marks_completed_stories_and_invalidates_on_rework(graph_browser):
    from playwright.sync_api import expect
    from wf_composer.config import factory_preset
    page, _, _, _ = graph_browser
    result = page.evaluate("""async config => {
      const {mountGraph} = await import('/static/graph.js');
      const host = document.createElement('section');
      host.id = 'run-map';
      document.body.append(host);
      const run = {status:'running',phase:'verify',stories:[{id:'S1'},{id:'S2'}]};
      config.phases.review.gate.mode = 'human';
      const graph = mountGraph(host, {config,run});
      const events = [{kind:'phase_completed',phase:'build',story_id:'S1'}];
      const at = () => host.querySelector('[data-phase=build]').dataset.state;
      graph.updateRun(run, events);
      const partial = at();
      events.push({kind:'phase_completed',phase:'build',story_id:'S2'});
      graph.updateRun(run, events);
      const past = at();
      events.push({kind:'phase_completed',phase:'verify',story_id:'S2'},
                  {kind:'transition',phase:'build',story_id:'S2'});
      graph.updateRun({...run,phase:'build'}, events);
      const active = at();
      graph.updateRun({...run,phase:'verify'}, events);
      const reopened = at();
      const rework = [{kind:'phase_completed',phase:'plan',story_id:null},
        {kind:'decision',phase:'approve',payload:{action:'rework',args:{phase:'plan',story_ids:['S1','S2']}}},
        {kind:'phase_completed',phase:'plan',story_id:'S1'}];
      const plan = () => host.querySelector('[data-phase=plan]').dataset.state;
      graph.updateRun(run, rework);
      const remaining = plan();
      graph.updateRun(run, [...rework, {kind:'phase_completed',phase:'plan',story_id:'S2'}]);
      const finished = plan();
      graph.updateRun({...run, phase:'review', story_id:'S1', corrections_left:1, review_retries_left:0}, rework);
      return [partial, past, active, reopened, graph.presetCommands().length, remaining, finished];
    }""", factory_preset("fast"))
    assert result == ["on", "past", "running", "on", 0, "on", "past"]
    run_map = page.locator("#run-map")
    note = run_map.locator(".graph-map [data-phase=review] .phase-title")
    expect(note).to_have_attribute("title", re.compile("Осталось исправлений · 1"))
    expect(note).to_have_attribute("title", re.compile("Отказ на выходе → решение человека. Осталось повторов · 0"))
    expect(run_map.locator(".timeline-edit-button")).to_have_count(0)
    expect(run_map.locator(".graph-map :is(input, select, textarea, [data-toggle-phase])")).to_have_count(0)

def test_per_reviewer_prompts_survive_phase_switch_and_reload(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, _ = graph_browser
    page.locator(".graph-node[data-phase=review]").locator(".phase-title").click()
    lane = page.locator("[data-lane=review]")
    roles = lane.locator('[data-step^="role:"], [data-step="adversarial"]')
    roles.get_by_label("Безопасность",exact=True).check()
    expand_step(lane,"role:correctness")
    lane.get_by_label("Арбитр · перепроверка замечаний").check()
    roles.get_by_label("Модель · Арбитр").select_option("fixture-judge")
    roles.get_by_label("Модель · Безопасность").select_option("fixture-executor")
    for name in ("Безопасность", "Корректность", "Арбитр"):
        roles.get_by_label("Промпт · " + name, exact=True).fill("Отдельная инструкция " + name)
    lane.get_by_label("Решение человека",exact=True).check()
    lane.get_by_label("Судья",exact=True).check()
    lane.get_by_label("Промпт · Судья").fill("Проверить заключения")
    close_phase(page,"review")
    expect(lane.locator("[data-step=adversarial]")).to_have_attribute("data-help", re.compile("Арбитр при наличии заключений"))
    expect(lane.locator("[data-step=clean_runs_required]")).to_have_attribute("data-help", re.compile("Чистых раундов подряд · 2"))
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    page.reload()
    page.locator(".graph-node[data-phase=review]").locator(".phase-title").click()
    expect(roles.get_by_label("Модель · Арбитр")).to_have_value("fixture-judge")
    expect(roles.get_by_label("Модель · Безопасность")).to_have_value("fixture-executor")
    for name in ("Безопасность", "Корректность", "Арбитр"):
        expect(roles.get_by_label("Промпт · " + name, exact=True)).to_have_value("Отдельная инструкция " + name)
    assert app.settings.prompt_snapshot(pid)["review"]["reviewer:judge"]["text"] == "Проверить заключения"

def test_empty_prompt_restores_version_and_human_gate_always_waits(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, _ = graph_browser
    page.locator(".graph-node[data-phase=plan]").locator(".phase-title").click()
    plan = page.locator("[data-lane=plan]")
    plan.locator(".timeline-general .timeline-disclosure > summary").click()
    prompt = plan.get_by_label("Промпт исполнителя")
    prompt.fill("Сохранённая версия")
    close_phase(page,"plan")
    edit_phase(page,"plan")
    prompt.fill("  ")
    expect(page.get_by_text("Пустая версия не сохраняется.", exact=False)).to_be_visible()
    prompt.press("Tab")
    expect(prompt).to_have_value("Сохранённая версия")
    plan.get_by_label("Решение человека",exact=True).check()
    expect(plan.get_by_label("Судья",exact=True)).not_to_be_checked()
    expect(plan.get_by_label("Когда запрашивать решение")).to_have_count(0)
    close_phase(page,"plan")
    page.locator(".folder-heading").first.hover()
    page.locator(".project-menu-trigger").first.click()
    page.get_by_role("button", name="Задачи", exact=True).click()
    assert len(app.settings.prompt_history(pid, "plan", "executor")) == 1


def test_map_prompt_versions_sync_with_gate_and_snapshot(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, tid = graph_browser
    plan = edit_phase(page, "plan")
    plan.locator(".timeline-general .timeline-disclosure > summary").click()
    expect(page.locator(".graph-inspector")).to_have_count(0)
    prompt = plan.get_by_label("Промпт исполнителя", exact=True)
    prompt.fill("Составь спецификацию.")
    close_phase(page, "plan")
    edit_phase(page, "plan")
    expect(prompt).to_have_value("Составь спецификацию.")
    expect(plan.locator(".timeline-general .prompt-version")).to_contain_text("версия 1")
    prompt.fill("Укажи критерии.")
    expect(prompt).to_be_focused()
    review = edit_phase(page, "review")
    prompts = app.settings.prompt_snapshot(pid)
    assert prompts["plan"]["executor"]["text"] == "Укажи критерии."
    assert prompts.get("enrich", {}).get("executor", {}).get("text") != "Составь спецификацию."
    role = expand_step(review, "role:correctness")
    exit_role = review.locator('[data-step="reviewer:correctness"]')
    exit_role.get_by_label("Корректность", exact=True).check()
    judge = role.get_by_label("Промпт · Корректность", exact=True)
    judge.fill("Проверь контракт.")
    expect(exit_role.get_by_label("Промпт · Корректность")).to_have_value("Проверь контракт.")
    exit_role.get_by_label("Модель · Корректность").select_option("fixture-judge")
    expect(role.get_by_label("Модель · Корректность")).to_have_value("fixture-judge")
    close_phase(page, "review")
    page.reload()
    expand_step(edit_phase(page, "review"), "role:correctness")
    expect(judge).to_have_value("Проверь контракт.")
    close_phase(page,"review")
    page.evaluate("""async ({config,prompts}) => {
      const {mountGraph} = await import('/static/graph.js');
      const host = document.body.appendChild(document.createElement('section'));
      host.id = 'history-prompts';
      mountGraph(host,{config,run:{status:'done',prompts}});
    }""", {"config": app.settings.get_workflow(tid), "prompts": prompts})
    page.locator("#history-prompts [data-phase=plan] .phase-title").click()
    past = page.locator("#history-prompts [data-lane=plan] .timeline-general")
    historical = past.get_by_label("Промпт исполнителя", exact=True)
    expect(historical).to_have_value("Укажи критерии.")
    expect(historical).to_be_disabled()
    expect(past.locator(".prompt-version")).to_contain_text("версия " + str(prompts["plan"]["executor"]["version"]))


def test_live_markers_follow_components_and_keep_epic_membership(graph_browser):
    from playwright.sync_api import expect
    from wf_composer.config import factory_preset
    page, _, _, _ = graph_browser
    page.evaluate("""async config => {
      const {mountGraph} = await import('/static/graph.js');
      const host = document.createElement('section');
      host.id='marker-test';
      document.body.replaceChildren(host);
      Object.assign(config.phases.review.gate,{mode:"agent",reviewers:["security"]});
      config.phases.review.settings.roles=["security"];
      config.phases.verify.settings.checks=["test","lint"];
      config.phases.approve.enabled=true;
      const run={phase:"plan",status:"running",stories:[
        {id:"S1",title:"Импорт",description:"Загрузка <button>данных</button>"},
        {id:"S2",title:"Экспорт",description:"CSV"},
        {id:"S3",title:"Профиль",description:"Данные клиента"}]};
      const graph=mountGraph(host,{config,run});
      const epics=[{id:"E1",title:"Файлы",description:"Обмен данными",story_ids:["S1","S2"]},
                   {id:"E2",title:"Клиент",story_ids:["S3"]}];
      window.advance=(state,changes={},events=[])=>graph.updateRun({...run,...state,
        map_progress:{epics,hierarchical:true,upcoming:{S2:"build",S3:"build"},...changes}},events);
      window.advance({});
    }""", factory_preset("fast"))
    route=page.locator("#marker-test .workflow-route")
    def glinting():
        return route.locator(".run-marker").evaluate_all("""markers => markers
          .filter(m => getComputedStyle(m, '::after').animationName === 'marker-glint')
          .map(m => m.textContent)""")
    page.emulate_media(reduced_motion="no-preference")
    def badges(phase, step):
        return route.locator(f'[data-lane="{phase}"] [data-for-step="{step}"] .run-marker')
    expect(badges("plan","engine")).to_have_text(["E1","S1","E1","S2","E2","S3"])
    assert route.locator(".marker-pair").evaluate_all("""pairs => pairs.every((pair,i) => {
        const [epic,story] = [...pair.children].map(c=>c.getBoundingClientRect());
        const last = pair.closest("[data-lane]").querySelector(".workflow-steps > li:last-child");
        return epic.right < story.left && epic.top === story.top && epic.top > last.getBoundingClientRect().bottom
            && (!i || epic.top > pairs[i-1].getBoundingClientRect().bottom);
    })""")
    story=route.locator('.run-marker[data-id="S1"]')
    story.hover()
    tip=page.get_by_role("tooltip")
    expect(tip).to_contain_text("Импорт")
    expect(tip).to_contain_text("Загрузка <button>данных</button>")
    expect(tip.locator("button")).to_have_count(0)
    page.evaluate("advance({phase:'build',story_id:'S1'},{stage:'classification'})")
    expect(badges("build","classification")).to_have_text(["E1","S1"])
    expect(badges("build","implementation")).to_have_text(["E1","S2","E2","S3"])
    assert glinting() == ["E1","S1"]
    page.emulate_media(reduced_motion="reduce")
    assert glinting() == []
    page.emulate_media(reduced_motion="no-preference")
    expect(route.locator('.run-marker[data-status="queued"][data-kind="story"]')).to_have_count(2)
    page.evaluate("advance({phase:'verify',story_id:'S1'},{stage:'tests',check:'lint'})")
    expect(badges("verify","check:lint")).to_have_text(["E1","S1"])
    expect(route.locator("[data-run-state=running]")).to_have_attribute("data-step","check:lint")
    expect(route.locator("[data-progress=passed][data-step]")).to_have_attribute("data-step","check:test")
    assert route.locator("[data-step]:not([data-progress=passed])").evaluate_all(
        "bars=>new Set(bars.map(b=>getComputedStyle(b).backgroundColor)).size") == 1
    route.locator('.run-marker[data-id="E1"][data-for-story="S1"]').hover()
    expect(route.locator('.run-marker[data-related=true][data-kind=story]')).to_have_count(2)
    expect(route.locator('.run-marker[data-id="S2"]')).to_have_attribute("data-related","true")
    expect(route.locator('.run-marker[data-id="S3"]')).to_have_attribute("data-related","false")
    page.mouse.move(2,2)
    expect(route.locator('.run-marker[data-related]')).to_have_count(0)
    page.evaluate("advance({phase:'review',story_id:'S1'},{stage:'review',reviewer:'security'})")
    expect(badges("review","role:security")).to_have_text(["E1","S1"])
    page.evaluate("advance({phase:'review',story_id:'S1'},{stage:'gate',reviewer:'security'})")
    expect(badges("review","reviewer:security")).to_have_text(["E1","S1"])
    page.evaluate("""advance({phase:'build',story_id:'S2',status:'waiting',decision:{kind:'manual_pause'}},
        {},[{kind:'phase_completed',phase:'review',story_id:'S1'}])""")
    expect(story).to_have_attribute("data-status","done")
    epic=route.locator('.run-marker[data-id="E1"][data-for-story="S2"]')
    expect(epic).to_have_attribute("data-status","paused")
    assert glinting() == []
    epic.focus()
    expect(tip).to_contain_text("Обмен данными")
    expect(story).to_have_attribute("data-related","true")
    paused=epic.evaluate("el=>getComputedStyle(el).color")
    expect(tip).to_contain_text("Завершено Story · 1 из 2")
    page.evaluate("advance({phase:'approve',status:'waiting',decision:{kind:'approve'}})")
    expect(badges("approve","human")).to_have_count(6)
    expect(epic).to_have_attribute("data-status","waiting")
    assert glinting() == []
    assert paused != epic.evaluate("el=>getComputedStyle(el).color")
    page.evaluate("""advance({phase:'build',story_id:'S2'},{stage:'build',upcoming:{S2:'build',S3:'build'},
        return_from:'approve',returns:{S3:'approve'}},
        [{kind:'phase_completed',phase:'approve'},{kind:'transition',phase:'build',story_id:'S2'}])""")
    expect(badges("build","implementation")).to_have_text(["E1","S2","E2","S3"])
    assert glinting() == ["E1","S2"]
    expect(epic).to_have_attribute("data-status","rework")
    expect(route.locator('.run-marker[data-id="S2"]')).to_have_attribute("data-status","rework")
    expect(route.locator('[data-run-state=running]')).to_have_attribute("data-step","implementation")
    expect(story).to_have_attribute("data-status","done")
    expect(route.locator(".run-marker")).to_have_count(6)
    page.evaluate("""advance({phase:'review',story_id:null,status:'waiting',decision:{kind:'offer_review'}},
        {pending:['S1','S3'],upcoming:{S1:'review',S3:'review'}},
        [{kind:'phase_completed',phase:'verify',story_id:'S2'}])""")
    expect(badges("review","verdict")).to_have_text(["E1","S1","E2","S3"])
    expect(route.locator('.run-marker[data-id="S2"]')).to_have_attribute("data-status","done")
    page.set_viewport_size({"width":390,"height":800})
    expect(story).to_be_visible()
    assert route.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    page.evaluate("""() => {
        window.replayRecovery = (started, action="resume") => advance({phase:"review",story_id:"S1"}, {reviewer:"security"}, [
          {kind:"phase_completed",phase:"build",story_id:"S1"},
          {kind:"transition",phase:"verify",story_id:"S1"},
          {kind:"phase_rejected",phase:"verify",story_id:"S1"},
          {kind:"transition",phase:"build",story_id:"S1"},
          ...(started ? [{kind:"phase_started",phase:"build",story_id:"S1"}] : []),
          {kind:"waiting",phase:"build",story_id:"S1",payload:{kind:"manual_pause"}},
          {kind:"decision",phase:"verify",story_id:"S1",payload:{action,args:action ? {retry_measurement:{mutation:"hash"}} : {}}},
          {kind:"phase_started",phase:"verify",story_id:"S1"},
          {kind:"phase_completed",phase:"verify",story_id:"S1"},
          {kind:"transition",phase:"review",story_id:"S1"},
        ]);
        replayRecovery(false);
    }""")
    build = route.locator('[data-lane="build"] [data-step="implementation"]')
    expect(build).to_have_attribute("data-progress", "passed")
    expect(route.locator('[data-lane="verify"] [data-step="check:lint"]')).to_have_attribute("data-progress", "passed")
    for action in ("resume", "retry"):
        page.evaluate("action=>replayRecovery(true,action)", action)
        expect(build).to_have_attribute("data-progress", "passed")
        expect(route.locator('[data-lane="build"] .phase-count')).to_have_text("1/3")
    page.evaluate("replayRecovery(true,null)")
    expect(build).not_to_have_attribute("data-progress", "passed")
    page.evaluate("""() => {
      const stories=Array.from({length:16},(_,i)=>({id:"S"+i,title:"История "+i}));
      const epics=Array.from({length:4},(_,i)=>({id:"E"+i,title:"Группа "+i,
        story_ids:stories.slice(i*4,i*4+4).map(s=>s.id)}));
      window.queueUpdate=()=>advance({phase:"review",story_id:"S0",stories,run_id:"run-a"},
        {reviewer:"security",epics,upcoming:Object.fromEntries(stories.slice(1).map(s=>[s.id,"build"]))});
      queueUpdate();
    }""")
    queue=route.locator(".story-queue")
    toggle=queue.get_by_role("button")
    page.set_viewport_size({"width":1440,"height":900})
    def phase_positions():
        # Positions and return paths are computed together on the next animation frame.
        assert_map_geometry(page)
        return route.locator(".lane-content").evaluate_all("""columns =>
            columns.map(c => c.getBoundingClientRect().top - c.closest('.workflow-route').getBoundingClientRect().top)""")
    expanded_positions = phase_positions()
    expect(queue.locator(".marker-pair")).to_have_count(15)
    expect(queue.locator('[data-kind="story"]:visible')).to_have_count(15)
    expect(queue.locator('[data-for-story="S1"]')).to_have_text("E0")
    expect(route.locator('[data-id="S0"][data-executing]')).to_be_visible()
    queue.locator('[data-id="S1"]').hover()
    expect(page.get_by_role("tooltip")).to_contain_text("В очереди · 1 из 15")
    toggle.click()
    page.evaluate("queueUpdate()")
    expect(toggle).to_have_attribute("aria-expanded","false")
    assert phase_positions() == expanded_positions
    expect(queue.locator(".queue-count:visible")).to_have_text(["3","4","4","4"])
    expect(queue.locator('[data-kind="story"]:visible')).to_have_count(0)
    expect(route.locator('[data-id="S0"][data-executing]')).to_be_visible()
    toggle.press("Enter")
    expect(toggle).to_have_attribute("aria-expanded","true")
    page.set_viewport_size({"width":390,"height":800})
    assert queue.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    assert route.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    page.evaluate("advance({phase:'plan',stories:[]},{hierarchical:false,task_text:'Задача целиком'})")
    expect(route.locator('.run-marker')).to_have_text("Задача")
    assert glinting() == ["Задача"]


def test_live_log_discussion_groups_answers_without_tool_noise(graph_browser):
    from playwright.sync_api import expect
    from wf_composer.config import factory_preset
    page, app, _, tid = graph_browser
    def answer(**request):
        text = request["prompt"]
        if "Interview the task owner" in text:
            return dict(status="ok", text=json.dumps(["Первый вопрос?", "Второй вопрос?"]))
        if "on an AI panel" in text:
            if "as the tester" in text:
                return dict(status="ok",text="Свободный ответ без нумерации")
            role = "Инженер" if "as the engineer" in text else "Продукт"
            return dict(status="ok", text="### 1. Первый\n"+role+" А\n"+"x"*8800+
                        "\n### 2. Второй\n**"+role+" Б** <button>данные</button>")
        if "As tester, return only missing answers" in text:
            return dict(status="ok",text=json.dumps({"Q001":"А","Q002":"Б"}))
        if "Synthesize" in text:
            return dict(status="ok",text=json.dumps({"Q001":"Итог 1","Q002":"Итог 2"},ensure_ascii=False))
        raise AssertionError(text[:60])
    app.engine.runner=answer
    cfg=factory_preset("fast")
    for key, phase in cfg["phases"].items():
        phase["enabled"]=key=="enrich"
    cfg["phases"]["enrich"]["settings"].update(briefing=True,respondent="ai_panel",depth="short",code_research=False)
    app.engine.start(tid,cfg)
    page.reload()
    expect(page.locator(".mon-meta")).to_contain_text("Завершён",timeout=12000)
    page.get_by_role("button", name="Logs", exact=True).click()
    log=page.locator(".mon-live-log")
    log.get_by_role("button",name="Обсуждение",exact=True).click()
    talk=log.locator(".journal-discussion")
    expect(talk).to_contain_text("Готово 2 из 2")
    assert "log=discussion" in page.url
    page.reload()
    page.get_by_role("button", name="Logs", exact=True).click()
    expect(talk).to_be_visible()
    expect(talk.locator(".talk-question")).to_have_count(2)
    question=talk.locator(".talk-question").last
    question.locator("summary").click()
    for part in ["Продукт Б","Инженер Б","Итог 2","нет однозначной нумерации"]:
        expect(question).to_contain_text(part)
    for part in ["Продукт А","Итог 1"]:
        expect(question).not_to_contain_text(part)
    expect(question.get_by_role("button",name="данные")).to_have_count(0)
    question.get_by_role("button",name="Весь ответ роли").click()
    expect(question).to_contain_text("Свободный ответ без нумерации")
    question.locator(".talk-author button").last.click()
    expect(log.locator(".journal-inspect .journal-modes")).to_be_visible()
    log.get_by_role("button",name="Ответ",exact=True).click()
    expect(log.locator(".journal-body")).to_contain_text("Итог 2")
    log.get_by_role("button",name="Обсуждение",exact=True).click()
    log.get_by_label("Этап журнала").select_option("panel_tester")
    # Keep both the unstructured original and the request to fill missing IDs.
    expect(talk.locator(".talk-call")).to_have_count(2)
    expect(talk).not_to_contain_text("Инженер Б")
    page.set_viewport_size({"width":390,"height":800})
    log.get_by_role("button",name="Сбросить",exact=True).click()
    expect(talk.locator(".talk-question")).to_have_count(2)
    assert log.evaluate("el=>el.scrollWidth<=el.clientWidth+1")



def test_live_log_discussion_shows_human_exchange(graph_browser):
    from playwright.sync_api import expect
    from wf_composer.config import factory_preset

    page, app, _, tid = graph_browser
    app.engine.runner = lambda **kwargs: dict(status="ok", text=json.dumps(["Кто принимает результат?"]))
    config = factory_preset("fast")
    for key, phase in config["phases"].items():
        phase["enabled"] = key == "enrich"
    config["phases"]["enrich"]["settings"].update(briefing=True, respondent="human", depth="short", code_research=False)
    run = app.engine.start(tid, config)
    page.reload()
    page.get_by_role("button", name="Logs", exact=True).click()
    log = page.locator(".mon-live-log")
    log.get_by_role("button", name="Обсуждение", exact=True).click()
    messages = log.locator(".talk-message[data-voice=human]")
    expect(messages.first).to_contain_text("Кто принимает результат?")
    decision = app.engine.state(run)["decision"]
    assert decision["kind"] == "brief_answer"
    app.engine.decide(run, decision["decision_id"], decision["revision"], "answer", {"answer": "Ведущий разработчик"})
    expect(messages.nth(1)).to_contain_text("Ведущий разработчик")
    expect(messages.nth(1)).to_contain_text("Ответ человека")


def test_live_log_discussion_keeps_failed_synthesis_on_retry(graph_browser):
    from playwright.sync_api import expect
    from wf_composer.config import factory_preset

    page, app, _, tid = graph_browser
    results = iter([
        dict(status="ok", text=json.dumps(["Один?", "Два?"])),
        *[dict(status="ok", text="### 1. Да\n### 2. Нет") for _ in range(3)],
        dict(status="failed", error="Проблема модели"),
        dict(status="ok", text=json.dumps({"Q001":"Итог А"})),
        dict(status="ok", text=json.dumps({"Q002":"Итог Б"})),
    ])
    app.engine.runner = lambda **kwargs: next(results)
    config = factory_preset("fast")
    for key, phase in config["phases"].items():
        phase["enabled"] = key == "enrich"
    config["phases"]["enrich"]["settings"].update(briefing=True, respondent="ai_panel", depth="short", code_research=False)
    run = app.engine.start(tid, config)
    page.reload()
    page.get_by_role("button", name="Logs", exact=True).click()
    log = page.locator(".mon-live-log")
    log.get_by_role("button", name="Обсуждение", exact=True).click()
    expect(log.locator("[data-voice=error]")).to_contain_text("Проблема модели")
    questions = log.locator(".talk-question")
    expect(questions.first.locator("small")).to_have_text("Ошибка")
    expect(questions.last.locator("small")).to_have_text("Ожидает")
    questions.first.locator("summary").click()
    decision = app.engine.state(run)["decision"]
    app.engine.decide(run, decision["decision_id"], decision["revision"], "retry")
    expect(log.locator(".talk-round-title")).to_contain_text("Готово 2 из 2", timeout=10000)
    expect(questions.first).to_contain_text("Ошибка вызова")
    expect(questions.first).to_contain_text("Итог А")
    questions.last.locator("summary").click()
    expect(questions.last).to_contain_text("Итог Б")
    expect(questions.last).not_to_contain_text("Ошибка вызова")
