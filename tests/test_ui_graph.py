import json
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
    page.locator(f'[data-edit-phase="{phase}"][aria-expanded=false]').click()
    lane = page.locator(f'[data-lane="{phase}"][data-editing]')
    lane.locator(":scope > h4").wait_for()
    return lane


def close_phase(page, phase):
    control = page.locator(f'[data-edit-phase="{phase}"]')
    control.click()
    page.locator(f'[data-edit-phase="{phase}"][aria-expanded=false]').wait_for()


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


def test_unified_phase_context_and_saved_assembly(graph_browser):
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    panel = page.get_by_role("complementary", name="Контекст перехода")
    output = panel.get_by_role("region", name="Результат фазы")
    enrich = edit_phase(page,"enrich")
    expect(panel).to_be_visible()
    expect(output).to_contain_text("context_pack.md")
    expect(output).to_contain_text("Project glossary")
    enrich.get_by_label("Глоссарий",exact=True).uncheck()
    expect(output).not_to_contain_text("Project glossary")
    assert app.workflow(tid)["phases"]["enrich"]["settings"]["use_glossary"]
    plan = edit_phase(page,"plan")
    expect(output).to_contain_text("plan.md")
    expect(panel.locator(".context-repeat").first).to_contain_text("Задача")
    expect(panel).to_contain_text("Полные дубли исключены")
    heading = plan.locator("h4").bounding_box()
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
    expect(panel.get_by_label("Включить · Задача")).not_to_be_checked()
    panel.get_by_text("Восстановить стандартный состав").click()
    expect(panel.get_by_label("Включить · Задача")).to_be_checked()
    panel.get_by_label("Свернуть контекст").click()
    expect(panel).to_have_count(0)
    page.get_by_label("Открыть контекст фазы").click()
    expect(panel).to_be_visible()
    panel.get_by_label("Свернуть контекст").click()
    expect(panel).to_have_count(0)
    verify = edit_phase(page,"verify")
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
    page.get_by_role("button",name="Контекст перехода").click()
    panel = page.locator(".transition-context")
    expect(panel.locator(".context-route")).to_have_text("Enrich → Plan")
    expect(panel.locator(".context-meta")).to_contain_text("Вход модели · 27")
    expect(panel.locator(".context-meta")).to_contain_text("Фактический запрос")
    panel.get_by_role("button",name="Текст запроса").click()
    assert panel.locator(".request-content pre").text_content() == calls[0]
    expect(panel.locator("pre button")).to_have_count(0)
    page.get_by_role("button",name="Настроить следующий запуск").click()
    app.settings.save_prompt(pid,"plan","executor","Edited later")
    edit_phase(page,"plan")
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
        assert bars.evaluate_all("""nodes => {
          const bounds = nodes.map(node => node.getBoundingClientRect());
          return bounds.every((box, i) => box.width > 0 && box.right <= innerWidth &&
            (!i || box.top >= bounds[i - 1].bottom));
        }""")
        enrich = diagram.locator("[data-lane=enrich] li")
        assert enrich.first.bounding_box()["x"] < enrich.last.bounding_box()["x"]
        if width == 1280:
            headings = route.all()
            assert headings[0].bounding_box()["y"] == headings[-1].bounding_box()["y"]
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
    expect(enrich.filter(has_text="Исследование кода")).to_have_count(0)
    editor = edit_phase(page, "enrich")
    editor.get_by_label("Исследование кода", exact=True).check()
    editor.get_by_text("Настройки брифинга", exact=True).click()
    editor.get_by_label("Кто отвечает").select_option("ai_panel")
    editor.get_by_label("Глубина брифинга").select_option("medium")
    close_phase(page, "enrich")
    expect(enrich).to_have_text([
        "Глоссарий", "Брифинг · AI-консилиум Средний · 5–7 вопросов", "База знаний", "Исследование кода",
        "Обогащение контекста Автоматически",
    ], use_inner_text=True)
    verify = edit_phase(page, "verify")
    checks = timeline.locator("[data-lane=verify] li")
    tests = verify.get_by_label("Тесты", exact=True)
    tests.uncheck()
    tests.check()
    close_phase(page, "verify")
    assert checks.all_text_contents().index("Тесты") < checks.all_text_contents().index("Линтер")


def test_enrich_editor_changes_components_and_saves_on_close(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, tid = graph_browser
    diagram = page.get_by_role("region", name="Схема воркфлоу")
    open_editor = diagram.get_by_role("button", name="Настроить Enrich на карте")
    lane = diagram.locator("[data-lane=enrich]")
    steps = lane.locator(".workflow-steps > li")
    headings = diagram.locator(".workflow-lane > h4")
    original_width = headings.first.bounding_box()["width"]
    expect(diagram.locator("[data-edit-phase]")).to_have_count(8)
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
    assert headings.first.bounding_box()["width"] > original_width
    assert steps.evaluate_all("""steps => steps.every(step =>
        step.getBoundingClientRect().right <= step.closest('li[data-lane]').querySelector('h4').getBoundingClientRect().right)""")
    heading = lane.locator(":scope > h4")
    phase_toggle = heading.get_by_role("switch", name="Фаза Enrich")
    close_editor = heading.get_by_role("button", name="Сохранить и закрыть настройки Enrich")
    expect(lane.get_by_role("button", name="Сохранить и закрыть", exact=True)).to_have_count(0)
    expect(phase_toggle).to_have_text("Включена")
    assert close_editor.bounding_box()["x"] - (phase_toggle.bounding_box()["x"] + phase_toggle.bounding_box()["width"]) >= 20
    assert model.bounding_box()["x"] + model.bounding_box()["width"] <= headings.nth(1).bounding_box()["x"]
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
    lane.get_by_text("Обогащение контекста", exact=True).click()
    lane.get_by_label("Режим обогащения").select_option("human_edit")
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
    expect(security.get_by_label("Модель · Security")).to_be_hidden()
    security_toggle.check()
    expect(gate).to_have_attribute("data-active", "true")
    expect(security.locator("details.timeline-disclosure")).to_have_attribute("open", "")
    security.get_by_label("Модель · Security").select_option("fixture-judge")
    security.get_by_label("Промпт · Security", exact=True).fill("Проверь итог брифинга.")
    security_toggle.uncheck()
    expect(security.get_by_label("Модель · Security")).to_be_hidden()
    expect(gate).to_have_count(0)
    security_toggle.check()
    expect(security.get_by_label("Модель · Security")).to_have_value("fixture-judge")
    expect(security.get_by_label("Промпт · Security", exact=True)).to_have_value("Проверь итог брифинга.")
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
    expect(open_editor).to_have_attribute("aria-expanded", "false")
    expect(lane.locator("input,select,textarea")).to_have_count(0)
    expect(lane).to_contain_text("Черновик с правкой человеком")
    saved = app.settings.get_workflow(tid)["phases"]["enrich"]
    assert saved["settings"]["code_research"] and saved["gate"]["max_retries"] == 4
    assert saved["gate"]["reviewers"] == ["security"]
    assert saved["gate"]["reviewer_models"]["security"] == "fixture-judge"
    assert app.settings.prompt_snapshot(pid)["enrich"]["reviewer:security"]["text"] == "Проверь итог брифинга."
    card.get_by_role("button", name="Открыть настройки Enrich").click()
    expect(page.locator(".graph-inspector")).to_have_count(0)
    expect(lane.get_by_role("checkbox", name="Security", exact=True)).to_be_checked()
    expect(lane.get_by_label("Режим проверки", exact=True)).to_have_count(0)
    expect(lane.get_by_label("Общая модель ревьюеров", exact=True)).to_be_visible()
    expect(lane.get_by_label("Промпт ревьюера", exact=True)).to_be_visible()
    expect(lane.get_by_label("Промпт · Security", exact=True)).to_have_value("Проверь итог брифинга.")
    page.reload()
    open_editor.click()
    expect(lane.get_by_label("Модель исполнителя")).to_have_value("fixture-executor")
    expect(security_toggle).to_be_checked()
    expect(judge).not_to_be_checked()
    expect(security.get_by_label("Модель · Security")).to_be_hidden()
    security.get_by_label("Настройки · Security").click()
    expect(security.get_by_label("Модель · Security")).to_have_value("fixture-judge")
    expect(security.get_by_label("Промпт · Security", exact=True)).to_have_value("Проверь итог брифинга.")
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
    expect(open_editor).to_be_visible()
    assert app.workflow(tid)["phases"]["enrich"]["settings"]["depth"] == "short"
    assert app.workflow(tid)["phases"]["enrich"]["settings"]["briefing"] is False
    expect(lane.locator(".workflow-steps > li").filter(has_text="Брифинг")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_enrich_gate_checkboxes_save_all_modes(graph_browser):
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    diagram = page.get_by_role("region", name="Схема воркфлоу")
    open_editor = diagram.get_by_role("button", name="Настроить Enrich на карте")
    close_editor = diagram.get_by_role("button", name="Сохранить и закрыть настройки Enrich")
    human = diagram.get_by_role("checkbox", name="Решение человека", exact=True)
    security = diagram.get_by_role("checkbox", name="Security", exact=True)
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
        expect(open_editor).to_be_visible()
        saved = app.settings.get_workflow(tid)["phases"]["enrich"]["gate"]
        assert (saved["mode"], saved["reviewers"]) == (expected_mode, reviewers)


def test_timeline_editors_save_phase_specific_settings(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, tid = graph_browser
    diagram = page.get_by_role("region", name="Схема воркфлоу")

    def open_editor(phase, title):
        diagram.get_by_role("button", name=f"Настроить {title} на карте").click()
        lane = diagram.locator(f'[data-lane="{phase}"][data-editing]')
        expect(lane.get_by_role("switch", name=f"Фаза {title}")).to_be_visible()
        expect(diagram.locator("[data-editing]")).to_have_count(1)
        expect(lane.get_by_label("Режим проверки", exact=True)).to_have_count(0)
        assert lane.locator("[data-step]").evaluate_all("""bars =>
            bars.length > 0 && bars.every(bar => bar.dataset.help && !bar.dataset.help.includes('undefined'))""")
        return lane

    architect = open_editor("architect", "Architect")
    architect.get_by_role("checkbox", name="Построение диаграммы Mermaid").check()
    architect.get_by_role("checkbox", name="Security", exact=True).check()
    architect.get_by_role("checkbox", name="Решение человека", exact=True).check()
    expand_step(architect, "human").get_by_label("Когда запрашивать решение").select_option("on_findings")
    architect.locator('[data-step="reviewer:security"]').get_by_label("Модель · Security").select_option("fixture-judge")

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
    participants.get_by_role("checkbox", name="Security").check()
    participants.get_by_label("Модель · Security").select_option("fixture-executor")
    expand_step(review, "thresholds").get_by_label("Дублирование, %").fill("11")
    expand_step(review, "clean_runs_required").get_by_label("Чистых раундов подряд").fill("3")

    approve = open_editor("approve", "Approve")
    condition = expand_step(approve, "condition")
    condition.get_by_label("Участие человека").select_option("any_trigger")
    condition.get_by_role("checkbox", name="Подтверждена находка Security").check()
    approve.get_by_role("checkbox", name="Security", exact=True).check()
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
    note = page.locator(".graph-map .review-guidance")
    expect(note).to_contain_text("Дефект → Build → Verify → Review")
    defect = review.locator("[data-return-kind=defect]")
    expect(defect).to_have_attribute("data-return-to", "build")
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
    expect(retry).to_have_count(0)
    expect(note).to_contain_text("Отказ на выходе → решение человека")
    expand_step(editor, "clean_runs_required").get_by_label("Чистых раундов подряд").fill("1")
    close_phase(page, "review")
    expect(review).to_contain_text("Отклонено → решение человека")
    expect(review.locator("[data-return-kind=clean]")).to_have_count(0)
    build = edit_phase(page, "build")
    expand_step(build, "implementation").get_by_label("Лимит исправлений Build").fill("0")
    close_phase(page, "build")
    expect(defect).to_have_count(0)
    expect(review).to_contain_text("Дефект → решение человека")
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
    for phase in ("verify", "approve"):
        expect(page.locator(f'[data-phase={phase}]')).to_contain_text("Пропуск · Build выключен")
    expect(page.locator("[data-phase=review]")).to_have_attribute("data-state", "on")
    expect(page.locator("[data-lane=review] [data-return-kind=defect]")).to_have_count(0)
    enabled.click()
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
    # Leave during the debounce window. The navigation must await the latest edit.
    page.get_by_role("button", name="Задачи", exact=True).click()
    expect(page.get_by_role("heading", name="Карта фаз")).to_have_count(0)
    page.get_by_role("button", name="Командный центр", exact=True).click()
    expect(page.get_by_role("heading", name="Карта фаз")).to_be_visible()
    page.locator('[data-phase=plan]').locator(".phase-title").click()
    expect(plan.get_by_label("Движок SDD")).to_have_value("openspec")
    close_phase(page,"plan")
    expect(page.locator('[data-lane=plan]')).to_contain_text("Отклонено → повтор · лимит 5")
    expect(page.locator('[data-lane=plan]')).to_contain_text("План · OpenSpec")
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
    page.get_by_role("button",name="Live Log",exact=True).click()
    log = page.locator(".mon-live-log")
    expect(log.locator(".journal-call")).to_have_count(3)
    log.get_by_label("Этап журнала").select_option("gate")
    expect(log.locator(".journal-call")).to_have_count(2)
    log.get_by_role("button",name="Сессия 2 · новая").click()
    expect(log.locator(".journal-call")).to_have_count(1)
    expect(log).to_contain_text("Проверка результата · Security")
    log.get_by_text("Запрос и ответ",exact=True).click()
    log.get_by_role("button",name="Текст запроса").click()
    expect(log.locator(".journal-body pre")).to_contain_text("Assess this phase output as security")
    log.get_by_role("button",name="Ответ",exact=True).click()
    expect(log.locator(".journal-body pre")).to_contain_text("Verified <button>")
    expect(log.locator(".journal-body button")).to_have_count(0)
    log.get_by_role("button",name="Сбросить").click()
    expect(log.locator(".journal-call")).to_have_count(3)
    expect(page.locator(".mon-trace li")).to_have_count(2)
    page.get_by_role("button",name="Журнал · Plan",exact=True).click()
    expect(log.get_by_label("Фаза журнала")).to_have_value("plan")
    page.get_by_role("button",name="Отчёты",exact=True).click()
    expect(page.locator(".run-reports .report-reading")).to_contain_text("Plan result")
    page.get_by_role("button",name="Исходник").click()
    expect(page.locator(".mon-report pre")).to_contain_text("## Исполнение")
    page.get_by_role("button",name="Расход по задаче").click()
    expect(page.get_by_label("Область",exact=True)).to_have_value(tid)


def test_graph_template_is_independent_and_survives_reload(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, tid = graph_browser
    page.get_by_text("Пресеты и шаблоны", exact=True).click()
    page.get_by_label("Исходная конфигурация").select_option("p/deep")
    page.get_by_role("button", name="Применить к задаче").click()
    page.get_by_label("Название шаблона").fill("Проверка <UI>")
    page.get_by_role("button", name="Сохранить шаблон").click()
    expect(page.get_by_label("Исходная конфигурация")).to_have_value("t/Проверка <UI>")
    page.locator('[data-phase=build]').locator(".phase-title").click()
    page.get_by_role("switch", name="Фаза Build").click()
    close_phase(page,"build")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    page.reload()
    expect(page.locator('[data-phase=verify]')).to_contain_text("Пропуск · Build выключен")
    assert app.settings.get_template(pid, "Проверка <UI>")["phases"]["build"]["enabled"]
    assert not app.settings.get_workflow(tid)["phases"]["build"]["enabled"]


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
    page.locator("[data-edit-phase=plan]").click()
    assert started.wait(5)
    try:
        engine.select_option("speckit")
    finally:
        gate.set()
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    assert received == ["openspec", "speckit"]
    assert app.settings.get_workflow(tid)["phases"]["plan"]["settings"]["engine"] == "speckit"

def test_mobile_map_opens_one_inline_editor_without_moving_inspector(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    page.goto(page.url + "&panel=config")
    page.reload()
    expect(page.locator(".mon-inspector-tabs [role=tab]")).to_have_text(["Live Log", "Diff", "Browser"])
    expect(page.get_by_role("tab", name="Live Log")).to_have_attribute("aria-selected", "true")
    page.set_viewport_size({"width": 390, "height": 844})
    verify = page.locator(".graph-node[data-phase=verify]")
    verify.locator(".phase-title").click()
    control = page.locator("[data-edit-phase=verify]")
    expect(control).to_be_focused()
    expect(control).to_be_in_viewport()
    expect(page.locator("[data-editing]")).to_have_count(1)
    expect(page.get_by_role("tab",name="Phase Config")).to_have_count(0)
    close_phase(page,"verify")
    expect(control).to_be_focused()
    expect(verify).to_be_in_viewport()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def assert_map_geometry(page):
    # Return arrows must connect the actual step and its target, including after zoom.
    page.wait_for_function("""() => {
      const route = document.querySelector('.workflow-route');
      const sources = [...route.querySelectorAll('[data-return-to]')];
      const paths = [...document.querySelectorAll('.workflow-returns > path')];
      return sources.length === paths.length && paths.every((path, i) => {
        const source = sources[i], from = source.getBoundingClientRect();
        const to = route.querySelector('[data-lane="'+source.dataset.returnTo+'"] li:not([data-active=false])').getBoundingClientRect();
        const transform = path.getScreenCTM();
        const start = path.getPointAtLength(0).matrixTransform(transform);
        const end = path.getPointAtLength(path.getTotalLength()).matrixTransform(transform);
        return path.hasAttribute('marker-end') && Math.abs(start.x-from.left) < 1 &&
          Math.abs(start.y-(from.top+from.height/2)) < 1 && Math.abs(end.x-to.left) < 1 &&
          end.y >= to.top && end.y <= to.bottom && end.y < start.y;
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
    page.evaluate("window.scrollTo(0, 0)")
    expect(tooltip).to_have_count(0)
    page.mouse.move(1, 1)
    review.get_by_label("Судья", exact=True).focus()
    page.keyboard.press("Tab")
    field = reviewer.get_by_role("checkbox")
    expect(field).to_be_focused()
    expect(tooltip).to_contain_text("риски для безопасности")
    expect(field).to_have_attribute("aria-describedby", tooltip.get_attribute("id"))
    page.keyboard.press("Escape")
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
        # Both views must place all phases in one chronological sequence.
        assert page.locator(".workflow-steps > li").evaluate_all("""steps => {
            const boxes = steps.map(step => step.getBoundingClientRect());
            return boxes.every((box, i) => box.width > 0 && (!i || box.top >= boxes[i - 1].bottom));
        }""")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert_map_geometry(page)
        return plan.evaluate("""lane => {
            const column = lane.querySelector('h4').getBoundingClientRect();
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
                            && bounds.left > box.left && bounds.right < box.right;
                    });
            });
        }""")
    close_phase(page, "plan")
    for width in (390, 1280):
        saved = positions(width)
        for key in ("engine", "reviewer:judge", "human", "decomposition_mode", "decomposition_approval"):
            assert saved[key] == pytest.approx(editing[width][key], abs=0.001)

    build = edit_phase(page, "build")
    expand_step(build, "implementation").get_by_label("Лимит исправлений Build").fill("0")
    expect(page.locator('.workflow-steps [data-return-kind="defect"]')).to_have_count(0)
    positions(1280)


def test_single_full_width_map_without_phase_panel(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    chart = page.locator(".graph-map")
    timeline = chart.locator(".timeline-viewport")
    expect(page.locator(".phase-settings-panel, .pipeline-viewport")).to_have_count(0)
    expect(page.get_by_role("heading", name="Настройка фаз")).to_have_count(0)
    expect(chart.locator("[data-edit-phase]")).to_have_count(8)
    for width in (390, 1280):
        page.set_viewport_size({"width": width, "height": 900})
        assert abs(chart.bounding_box()["width"] - timeline.bounding_box()["width"]) <= 2
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    editor = edit_phase(page, "review")
    expect(editor.locator(".phase-output")).to_contain_text("review.json")
    expect(editor.locator(".assembly-row").first).to_be_visible()
    collapsed_height = timeline.bounding_box()["height"]
    expand_step(editor, "gate")
    expect(editor.get_by_label("Промпт ревьюера", exact=True)).to_be_visible()
    assert timeline.bounding_box()["height"] > collapsed_height
    assert timeline.evaluate("el => el.scrollHeight === el.clientHeight && el.clientHeight > innerHeight")
    page.evaluate("window.scrollBy(0, 180)")
    page.wait_for_function("""() => {
        const bounds = selector => document.querySelector(selector).getBoundingClientRect();
        const top = bounds('.command-telemetry').bottom;
        return Math.abs(bounds('[data-lane=review] h4').top - top) < 1 &&
               Math.abs(bounds('.phase-side').top - bounds('.timeline-editor').top) < 1;
    }""")
    expect(chart.locator(".workflow-returns > path").first).to_be_visible()
    assert_map_geometry(page)
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    assert chart.evaluate("""map => {
        const bounds = selector => map.querySelector(selector).getBoundingClientRect();
        return bounds('.phase-side').bottom <= bounds('.workflow-omitted').top + 1;
    }""")
    editor.locator('[data-step="gate"] summary').first.click()
    assert timeline.bounding_box()["height"] == pytest.approx(collapsed_height, abs=1)
    close_phase(page, "review")
    page.get_by_label("Пресет пайплайна").select_option("p/deep")
    for width in (390, 1280):
        page.set_viewport_size({"width":width, "height":700})
        assert timeline.evaluate("el => el.scrollHeight === el.clientHeight && el.clientHeight > innerHeight")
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
    expect(page.locator(".command-telemetry .metric")).to_have_count(3)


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
    preset = page.get_by_label("Пресет пайплайна")
    preset.select_option(label="Только Review")
    expect(page.locator(".workflow-lane")).to_have_count(1)
    expect(page.locator("[data-phase=review]")).to_have_attribute("data-selected","true")
    review = page.locator("[data-lane=review]")
    expect(review).to_contain_text("Замечания → отчёт")
    expect(page.locator(".graph-map .review-guidance")).to_contain_text("в режиме чтения")
    expect(page.locator(".workflow-returns > path")).to_have_count(0)
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    page.reload()
    expect(preset).to_have_value("p/review")
    editor = edit_phase(page, "review")
    expect(editor.get_by_role("switch")).to_be_enabled()
    expect(editor.get_by_role("switch")).to_be_checked()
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
    expect(reset).to_have_text("100%")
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
    expect(build.locator(".phase-count")).to_have_text("1 из 2 Story")
    expect(build.get_by_role("progressbar")).to_have_attribute("aria-valuenow", "1")
    expect(build.locator("h4")).not_to_have_attribute("data-progress","passed")
    assert color("reviewer:security") == green
    assert passed(page.locator('[data-lane="verify"]')) == ["check:test"]
    page.evaluate("""progress({phase:'verify',map_progress:{check:'lint',failed_checks:['test']}})""")
    assert passed(page.locator('[data-lane="verify"]')) == []
    page.evaluate("progress({phase:'verify',story_id:'S2',map_progress:{check:'test'}})")
    assert passed(build) == []
    assert color("implementation") != green
    expect(build.locator(".phase-count")).to_have_text("1 из 2 Story")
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
    expect(page.locator('[data-lane="test_first"] .phase-count')).to_have_text("2 из 16 Story")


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
    note = run_map.locator(".graph-map .review-guidance")
    expect(note).to_contain_text("Осталось исправлений · 1")
    expect(note).to_contain_text("Отказ на выходе → решение человека. Осталось повторов · 0")
    expect(run_map.locator(".timeline-edit-button")).to_have_count(0)
    expect(run_map.locator(".graph-map :is(input, select, textarea, [data-toggle-phase])")).to_have_count(0)

def test_per_reviewer_prompts_survive_phase_switch_and_reload(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, _ = graph_browser
    page.locator(".graph-node[data-phase=review]").locator(".phase-title").click()
    lane = page.locator("[data-lane=review]")
    roles = lane.locator('[data-step^="role:"], [data-step="adversarial"]')
    roles.get_by_label("Security",exact=True).check()
    expand_step(lane,"role:correctness")
    lane.get_by_label("Перепроверять находки агентом Adversarial").check()
    roles.get_by_label("Модель · Adversarial").select_option("fixture-judge")
    roles.get_by_label("Модель · Security").select_option("fixture-executor")
    for name in ("Security", "Correctness", "Adversarial"):
        roles.get_by_label("Промпт · " + name, exact=True).fill("Отдельная инструкция " + name)
    lane.get_by_label("Решение человека",exact=True).check()
    lane.get_by_label("Судья",exact=True).check()
    lane.get_by_label("Промпт · Судья").fill("Проверить заключения")
    close_phase(page,"review")
    expect(lane).to_contain_text("Adversarial при наличии заключений")
    expect(lane).to_contain_text("Чистых раундов подряд · 2")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    page.reload()
    page.locator(".graph-node[data-phase=review]").locator(".phase-title").click()
    expect(roles.get_by_label("Модель · Adversarial")).to_have_value("fixture-judge")
    expect(roles.get_by_label("Модель · Security")).to_have_value("fixture-executor")
    for name in ("Security", "Correctness", "Adversarial"):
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
    exit_role.get_by_label("Correctness", exact=True).check()
    judge = role.get_by_label("Промпт · Correctness", exact=True)
    judge.fill("Проверь контракт.")
    expect(exit_role.get_by_label("Промпт · Correctness")).to_have_value("Проверь контракт.")
    exit_role.get_by_label("Модель · Correctness").select_option("fixture-judge")
    expect(role.get_by_label("Модель · Correctness")).to_have_value("fixture-judge")
    close_phase(page, "review")
    page.reload()
    expand_step(edit_phase(page, "review"), "role:correctness")
    expect(judge).to_have_value("Проверь контракт.")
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
    expect(badges("plan","engine")).to_have_text(["E1","S1","S2","E2","S3"])
    story=route.locator('.run-marker[data-id="S1"]')
    story.hover()
    tip=page.get_by_role("tooltip")
    expect(tip).to_contain_text("Импорт")
    expect(tip).to_contain_text("Загрузка <button>данных</button>")
    expect(tip.locator("button")).to_have_count(0)
    page.evaluate("advance({phase:'build',story_id:'S1'},{stage:'classification'})")
    expect(badges("build","classification")).to_have_text(["E1","S1"])
    expect(badges("build","implementation")).to_have_text(["S2","E2","S3"])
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
    route.locator('.run-marker[data-id="E1"]').hover()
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
    epic=route.locator('.run-marker[data-id="E1"]')
    expect(epic).to_have_attribute("data-status","paused")
    assert glinting() == []
    epic.focus()
    expect(tip).to_contain_text("Обмен данными")
    expect(story).to_have_attribute("data-related","true")
    paused=epic.evaluate("el=>getComputedStyle(el).color")
    expect(tip).to_contain_text("Завершено Story · 1 из 2")
    page.evaluate("advance({phase:'approve',status:'waiting',decision:{kind:'approve'}})")
    expect(badges("approve","human")).to_have_count(5)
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
    expect(route.locator(".run-marker")).to_have_count(5)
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
        expect(route.locator('[data-lane="build"] .phase-count')).to_have_text("1 из 3 Story")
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
    expect(queue.locator(".queue-group")).to_have_count(4)
    expect(queue.locator('[data-kind="story"]:visible')).to_have_count(15)
    expect(queue.locator('[data-reference]')).to_have_text("E0")
    expect(route.locator('[data-id="S0"][data-executing]')).to_be_visible()
    queue.locator('[data-id="S1"]').hover()
    expect(page.get_by_role("tooltip")).to_contain_text("В очереди · 1 из 15")
    toggle.click()
    page.evaluate("queueUpdate()")
    expect(toggle).to_have_attribute("aria-expanded","false")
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
    page.get_by_role("button",name="Live Log",exact=True).click()
    log=page.locator(".mon-live-log")
    log.get_by_role("button",name="Обсуждение",exact=True).click()
    talk=log.locator(".journal-discussion")
    expect(talk).to_contain_text("Готово 2 из 2")
    assert "log=discussion" in page.url
    page.reload()
    page.get_by_role("button",name="Live Log",exact=True).click()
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
    page.get_by_role("button", name="Live Log", exact=True).click()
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
    page.get_by_role("button", name="Live Log", exact=True).click()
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
