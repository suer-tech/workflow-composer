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
        {"slug": "fixture-executor"}, {"slug": "fixture-judge"},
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


def test_workflow_diagram_tracks_effective_phases_and_commit(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    diagram = page.get_by_role("region", name="Схема воркфлоу")
    route = diagram.get_by_role("heading")
    phases = page.locator("[data-toggle-phase]")
    for toggle in phases.all():
        if toggle.get_attribute("aria-pressed") == "false":
            toggle.click()
    commit = page.get_by_role("button", name="Commit · автокоммит")
    if commit.get_attribute("aria-pressed") == "false":
        commit.click()
    expect(route).to_have_text(["Enrich", "Architect", "Plan", "Test-First", "Build", "Verify", "Review", "Approve", "Commit"])
    plan = page.get_by_label("Включить фазу Plan", exact=True)
    plan.click()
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
    plan.click()
    commit.click()
    expect(route.last).to_have_text("Approve")
    commit.click()
    page.get_by_label("Включить фазу Build", exact=True).click()
    expect(route).to_have_text(["Enrich", "Architect", "Plan", "Test-First"])
    expect(diagram.locator(".workflow-omitted span")).to_have_text(["Вне маршрута", "Build", "Verify", "Review", "Approve"])
    for toggle in phases.all():
        if toggle.get_attribute("aria-pressed") == "true":
            toggle.click()
    expect(diagram.get_by_text("Нет участвующих фаз")).to_be_visible()
    expect(route).to_have_count(0)


def test_timeline_follows_selected_steps_in_engine_order(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    timeline = page.get_by_role("region", name="Схема воркфлоу")
    enrich = timeline.locator("[data-lane=enrich] li")
    card = page.locator(".graph-node[data-phase=enrich]")
    research = card.get_by_role("button", name="Enrich · Исследование кода", exact=True)
    if research.get_attribute("aria-pressed") == "true":
        research.click()
    expect(enrich.filter(has_text="Исследование кода")).to_have_count(0)
    research.click()
    card.get_by_label("Кто отвечает").select_option("ai_panel")
    card.get_by_label("Глубина брифинга").select_option("medium")
    expect(enrich).to_have_text([
        "Глоссарий", "Брифинг · AI-консилиум Средний · 5–7 вопросов", "База знаний", "Исследование кода",
        "Обогащение контекста Автоматически",
    ], use_inner_text=True)
    verify = page.locator(".graph-node[data-phase=verify]")
    checks = timeline.locator("[data-lane=verify] li")
    tests = verify.get_by_role("button", name="Verify · Тесты", exact=True)
    tests.click()
    tests.click()
    assert checks.all_text_contents().index("Линтер") < checks.all_text_contents().index("Тесты")


def test_enrich_editor_changes_components_and_saves_on_close(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, tid = graph_browser
    diagram = page.get_by_role("region", name="Схема воркфлоу")
    open_editor = diagram.get_by_role("button", name="Настроить Enrich на карте")
    lane = diagram.locator("[data-lane=enrich]")
    steps = lane.locator(".workflow-steps > li")
    positions = {step.get_attribute("data-step"): step.bounding_box()["x"] for step in steps.all()}
    headings = diagram.locator(".workflow-lane > h4")
    columns = [heading.bounding_box()["x"] for heading in headings.all()]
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
    assert [heading.bounding_box()["x"] for heading in headings.all()] == columns
    for key, x in positions.items():
        assert lane.locator(f'[data-step="{key}"]').bounding_box()["x"] == x
    heading = lane.locator(":scope > h4")
    phase_toggle = heading.get_by_role("switch", name="Фаза Enrich")
    close_editor = heading.get_by_role("button", name="Сохранить и закрыть настройки Enrich")
    expect(lane.get_by_role("button", name="Сохранить и закрыть", exact=True)).to_have_count(0)
    assert close_editor.bounding_box()["x"] > phase_toggle.bounding_box()["x"]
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
    expect(gate).to_have_attribute("data-active", "false")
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
    expect(security.locator("details")).to_have_attribute("open", "")
    security.get_by_label("Модель · Security").select_option("fixture-judge")
    security.get_by_label("Промпт · Security", exact=True).fill("Проверь итог брифинга.")
    security_toggle.uncheck()
    expect(security.get_by_label("Модель · Security")).to_be_hidden()
    expect(gate).to_have_attribute("data-active", "false")
    security_toggle.check()
    expect(security.get_by_label("Модель · Security")).to_have_value("fixture-judge")
    expect(security.get_by_label("Промпт · Security", exact=True)).to_have_value("Проверь итог брифинга.")
    gate.get_by_text("Проверка результата", exact=True).click()
    limit = gate.get_by_label("Лимит повторов при отклонении")
    limit.fill("-1")
    close_editor.click()
    expect(limit).to_be_focused()
    limit.fill("4")
    card = page.locator(".graph-node[data-phase=enrich]")
    expect(card.get_by_label("Глубина брифинга")).to_have_value("medium")
    expect(card.get_by_label("Лимит повторов при отклонении")).to_have_value("4")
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
    inspector = page.locator(".graph-inspector")
    inspector.get_by_role("button", name="Проверка результата", exact=True).click()
    expect(inspector.get_by_role("checkbox", name="Security", exact=True)).to_be_checked()
    expect(inspector.get_by_label("Режим проверки", exact=True)).to_have_count(0)
    expect(inspector.get_by_label("Общая модель ревьюеров", exact=True)).to_have_count(0)
    expect(inspector.get_by_label("Промпт ревьюера", exact=True)).to_have_count(0)
    expect(inspector.get_by_label("Промпт · Security", exact=True)).to_have_value("Проверь итог брифинга.")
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
    expect(card.get_by_label("Глубина брифинга")).to_be_disabled()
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
        expect(diagram.locator("[data-editing]")).to_have_count(1)
        expect(lane.get_by_role("switch", name=f"Фаза {title}")).to_be_visible()
        return lane

    def expand(lane, step):
        block = lane.locator(f'[data-step="{step}"]')
        block.locator("summary").click()
        return block

    architect = open_editor("architect", "Architect")
    architect.get_by_role("checkbox", name="Построение диаграммы Mermaid").check()
    architect.get_by_role("checkbox", name="Security", exact=True).check()
    architect.get_by_role("checkbox", name="Решение человека", exact=True).check()
    expand(architect, "human").get_by_label("Когда запрашивать решение").select_option("on_findings")
    architect.locator('[data-step="reviewer:security"]').get_by_label("Модель · Security").select_option("fixture-judge")

    plan = open_editor("plan", "Plan")
    expand(plan, "engine").get_by_label("Движок SDD").select_option("openspec")
    expand(plan, "decomposition_mode").get_by_label("Декомпозиция", exact=True).select_option("auto")

    test_first = open_editor("test_first", "Test-First")
    phase_switch = test_first.get_by_role("switch")
    if phase_switch.get_attribute("aria-checked") == "false":
        phase_switch.click()
    expect(phase_switch).to_be_checked()
    test_first.get_by_role("checkbox", name="Карта ветвлений").check()

    build = open_editor("build", "Build")
    implementation = expand(build, "implementation")
    implementation.get_by_role("checkbox", name="Доступ к браузеру").check()
    implementation.get_by_label("Лимит исправлений Build").fill("5")

    verify = open_editor("verify", "Verify")
    verify.get_by_role("checkbox", name="Мутационные тесты").check()
    expand(verify, "language").get_by_label("Язык команд проекта").fill("python")
    verify.get_by_text("Промпт", exact=True).click()
    verify.get_by_label("Промпт исполнителя").fill("Проверь результаты тестов.")

    review = open_editor("review", "Review")
    participants = review.locator('[data-step="role:security"]')
    participants.get_by_role("checkbox", name="Security").check()
    participants.get_by_label("Модель · Security").select_option("fixture-executor")
    expand(review, "thresholds").get_by_label("Дублирование, %").fill("11")
    expand(review, "clean_runs_required").get_by_label("Чистых раундов подряд").fill("3")

    approve = open_editor("approve", "Approve")
    condition = expand(approve, "condition")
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
    settings = page.locator(".graph-node[data-phase=review]")
    defect = review.locator("[data-return-kind=defect]")
    expect(defect).to_have_attribute("data-return-to", "build")
    expect(review.locator("[data-return-kind=clean]")).to_have_attribute("data-return-to", "review")
    expect(review.locator("[data-return-kind=gate]")).to_have_count(0)
    settings.locator(".gate").click()
    retry = review.locator("[data-return-kind=gate]")
    expect(retry).to_have_attribute("data-return-to", "review")
    for width in (390, 1280):
        page.set_viewport_size({"width": width, "height": 900})
        page.wait_for_function("""() => {
          const route = document.querySelector('.workflow-route');
          const sources = [...route.querySelectorAll('[data-return-to]')];
          const paths = [...document.querySelectorAll('.workflow-returns > path')];
          return sources.length > 0 && sources.length === paths.length && paths.every((path, i) => {
            const source = sources[i], from = source.getBoundingClientRect();
            const to = route.querySelector('[data-lane="'+source.dataset.returnTo+'"] li').getBoundingClientRect();
            const transform = path.getScreenCTM();
            const start = path.getPointAtLength(0).matrixTransform(transform);
            const end = path.getPointAtLength(path.getTotalLength()).matrixTransform(transform);
            return path.hasAttribute('marker-end') && Math.abs(start.x-from.left) < 1 &&
              Math.abs(start.y-(from.top+from.height/2)) < 1 && Math.abs(end.x-to.left) < 1 &&
              end.y >= to.top && end.y <= to.bottom && end.y < start.y;
          });
        }""")
    settings.get_by_label("Лимит повторов при отклонении").fill("0")
    expect(retry).to_have_count(0)
    expect(review).to_contain_text("Отклонено → решение человека")
    settings.get_by_label("Чистых раундов подряд").fill("1")
    expect(review.locator("[data-return-kind=clean]")).to_have_count(0)
    build = page.locator(".graph-node[data-phase=build]")
    build.get_by_label("Лимит исправлений Build").fill("0")
    expect(defect).to_have_count(0)
    expect(review).to_contain_text("Дефект → решение человека")
    settings.locator(".square-switch").click()
    expect(review).to_have_count(0)
    expect(diagram.locator(".workflow-returns > path")).to_have_count(0)


def test_graph_build_dependencies_and_gate_role_settings(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, tid = graph_browser
    nodes = page.locator(".graph-node")
    assert nodes.evaluate_all("nodes => nodes.map(n => n.dataset.phase)") == [
        "enrich", "architect", "plan", "test_first", "build", "verify", "review", "approve"]
    page.locator('[data-phase=build]').locator(".phase-title").click()
    enabled = page.get_by_label("Фаза включена")
    enabled.uncheck()
    for phase in ("verify", "review", "approve"):
        expect(page.locator(f'[data-phase={phase}]')).to_contain_text("Пропуск · Build выключен")
    enabled.check()
    expect(page.locator('[data-phase=verify]')).to_have_attribute("data-state", "on")
    page.locator('[data-phase=plan]').locator(".phase-title").click()
    page.locator(".graph-inspector").get_by_label("Движок SDD").select_option("openspec")
    page.get_by_label("Модель исполнителя").select_option("fixture-executor")
    page.get_by_label("Промпт исполнителя").fill("Сформируй спецификацию.")
    page.get_by_role("button", name="Проверка результата", exact=True).click()
    page.get_by_label("Режим проверки").select_option("hybrid")
    page.locator(".graph-inspector").get_by_label("Модель · Судья", exact=True).select_option("fixture-judge")
    expect(page.locator(".graph-inspector").get_by_label("Когда запрашивать решение")).to_have_count(0)
    expect(page.get_by_text("После Pass решение человека обязательно.")).to_be_visible()
    page.get_by_label("Промпт ревьюера").fill("Проверь критерии приёмки.")
    page.locator(".graph-inspector").get_by_label("Лимит повторов при отклонении").fill("5")
    # Leave during the debounce window. The navigation must await the latest edit.
    page.get_by_role("button", name="Задачи", exact=True).click()
    expect(page.get_by_role("heading", name="Карта фаз")).to_have_count(0)
    page.get_by_role("button", name="Командный центр", exact=True).click()
    expect(page.get_by_role("heading", name="Карта фаз")).to_be_visible()
    page.locator('[data-phase=plan]').locator(".phase-title").click()
    expect(page.locator(".graph-inspector").get_by_label("Движок SDD")).to_have_value("openspec")
    expect(page.locator('[data-phase=plan]')).to_contain_text("↺ Plan · лимит 5")
    expect(page.locator(".graph-node[data-phase=plan]").get_by_label("Движок SDD")).to_have_value("openspec")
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
    page.get_by_label("Фаза включена").check()
    page.get_by_role("button", name="Проверка результата", exact=True).click()
    for mode in ("agent", "hybrid", "off", "human"):
        page.get_by_label("Режим проверки").select_option(mode)
        expect(node).to_contain_text("Общее решение человека")
        expect(node).not_to_contain_text("лимит")
        expect(page.locator(".graph-inspector").get_by_label("Лимит повторов при отклонении")).to_have_count(0)
        expect(page.locator(".graph-inspector").get_by_label("Когда запрашивать решение")).to_have_count(0)
        if mode in ("agent", "hybrid"):
            expect(node).to_contain_text("Рекомендации · judge")
            expect(page.get_by_text("Заключения Pass и Reject", exact=False)).to_be_visible()
        else:
            expect(node).not_to_contain_text("Рекомендации")
            expect(page.get_by_text("Заключения Pass и Reject", exact=False)).to_have_count(0)


def test_conditional_human_review_is_specific_to_architect_hybrid(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    page.locator(".graph-node[data-phase=architect]").locator(".phase-title").click()
    page.get_by_role("button", name="Проверка результата", exact=True).click()
    mode = page.get_by_label("Режим проверки")
    condition = page.locator(".graph-inspector").get_by_label("Когда запрашивать решение")
    mode.select_option("hybrid")
    condition.select_option("on_findings")
    mode.select_option("human")
    expect(condition).to_have_count(0)
    expect(page.get_by_text("Решение человека запрашивается всегда.")).to_be_visible()
    mode.select_option("hybrid")
    expect(condition).to_have_value("on_findings")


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
    page.get_by_label("Фаза включена").uncheck()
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
    engine = page.locator(".graph-inspector").get_by_label("Движок SDD")
    engine.select_option("openspec")
    assert started.wait(5)
    try:
        engine.select_option("speckit")
    finally:
        gate.set()
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    assert received == ["openspec", "speckit"]
    assert app.settings.get_workflow(tid)["phases"]["plan"]["settings"]["engine"] == "speckit"

def test_mobile_map_and_inspector_focus(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    page.set_viewport_size({"width": 390, "height": 844})
    verify = page.locator(".graph-node[data-phase=verify]")
    verify.locator(".phase-title").click()
    expect(page.locator(".graph-inspector")).to_be_focused()
    expect(page.get_by_role("heading", name="Verify · Инспектор")).to_be_in_viewport()
    page.get_by_role("button", name="К карте фаз").click()
    expect(verify).to_be_focused()
    expect(verify).to_be_in_viewport()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def assert_map_geometry(page):
    # Endpoints in screen coordinates must still touch the two cards after zoom.
    page.wait_for_function("""() => {
      const cards = [...document.querySelectorAll('.graph-map .graph-node,.graph-map .graph-delivery')];
      const paths = [...document.querySelectorAll('.graph-links > path')];
      if (cards.length !== 9 || paths.length !== 8) return false;
      const bounds = cards.map(c => c.getBoundingClientRect());
      const similar = (a,b) => Math.abs(a-b) < 1.5;
      if (!bounds.every((b, i) => similar(b.left, bounds[0].left) && (!i || b.top >= bounds[i-1].bottom))) return false;
      if (bounds.every(b => similar(b.height, bounds[0].height))) return false;
      return paths.every((path, i) => {
        const from = bounds[i], to = bounds[i+1];
        const transform = path.getScreenCTM();
        const start = path.getPointAtLength(0).matrixTransform(transform);
        const end = path.getPointAtLength(path.getTotalLength()).matrixTransform(transform);
        const sameRow = similar(from.top, to.top);
        return path.hasAttribute('marker-end') && (sameRow
          ? similar(start.x,from.right) && similar(end.x,to.left) &&
            similar(start.y,from.top+from.height/2) && similar(end.y,to.top+to.height/2)
          : similar(start.x,from.left+from.width/2) && similar(end.x,to.left+to.width/2) &&
            similar(start.y,from.bottom) && similar(end.y,to.top));
      });
    }""")


def test_settings_scroll_independently_beside_timeline(graph_browser):
    page, _, _, _ = graph_browser
    timeline = page.locator(".timeline-viewport")
    panel = page.get_by_role("region", name="Карточки фаз")
    chart = timeline.bounding_box()
    settings = panel.bounding_box()
    assert settings["x"] >= chart["x"] + chart["width"] - 1
    assert abs(settings["y"] - chart["y"]) < 2
    assert panel.evaluate("el => el.scrollHeight > el.clientHeight")
    assert page.locator(".phase-steps").evaluate_all("els => els.every(el => el.scrollHeight <= el.clientHeight + 1)")
    panel.hover()
    page_scroll = page.evaluate("window.scrollY")
    page.mouse.wheel(0, 360)
    page.wait_for_function("() => document.querySelector('.pipeline-viewport').scrollTop > 0")
    assert timeline.evaluate("el => el.scrollTop") == 0
    assert page.evaluate("window.scrollY") == page_scroll


def test_plan_fields_commit_and_launch_options(graph_browser):
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    plan = page.locator('[data-phase=plan]')
    inspector = page.locator('.graph-inspector')
    mode = plan.get_by_label("Декомпозиция", exact=True)
    engine = plan.get_by_label("Движок SDD", exact=True)
    expect(mode).to_have_value("existing")
    mode.select_option("auto")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    assert app.settings.get_workflow(tid)["phases"]["plan"]["settings"]["auto_slice"]
    mode.select_option("manual")
    expect(inspector.get_by_label("Декомпозиция")).to_have_value("manual")
    engine.select_option("openspec")
    expect(inspector.get_by_label("Движок SDD")).to_have_value("openspec")
    inspector.get_by_label("Движок SDD").select_option("speckit")
    expect(engine).to_have_value("speckit")
    plan.get_by_role("button", name="Открыть Epic и Story").click()
    expect(page.get_by_role("button", name="К списку Story")).to_be_focused()
    commit = page.get_by_role("button", name="Commit · автокоммит")
    expect(commit).to_have_attribute("aria-pressed", "false")
    commit.focus()
    commit.press("Space")
    expect(commit).to_have_attribute("aria-pressed", "true")
    expect(commit).to_contain_text("×")
    assert "после успешного завершения" in commit.get_attribute("title")
    page.get_by_role("button", name="Запустить задачу").click()
    merge = page.get_by_label("Слить изменения в базовую ветку после автокоммита")
    expect(merge).to_be_visible()
    expect(merge).not_to_be_checked()
    page.get_by_role("button", name="Отмена", exact=True).click()
    page.get_by_role("button", name="Включить фазу Build", exact=True).click()
    expect(commit).to_be_disabled()
    expect(commit).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="Запустить задачу").click()
    expect(merge).to_have_count(0)
    page.get_by_role("button", name="Отмена", exact=True).click()
    page.reload()
    expect(mode).to_have_value("manual")
    expect(engine).to_have_value("speckit")
    saved = app.settings.get_workflow(tid)
    assert saved["completion"]["auto_commit"] and not saved["phases"]["plan"]["settings"]["auto_slice"]
    expect(commit).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".command-telemetry .metric")).to_have_count(3)


def test_inline_switch_updates_saved_graph_and_build_dependants(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    switch = page.get_by_role("button", name="Включить фазу Build", exact=True)
    switch.click()
    expect(switch).to_have_attribute("aria-pressed", "false")
    expect(page.get_by_role("button", name="Включить фазу Verify", exact=True)).to_be_disabled()
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    page.reload()
    expect(switch).to_have_attribute("aria-pressed", "false")
    switch.click()
    expect(page.get_by_role("button", name="Включить фазу Verify", exact=True)).to_be_enabled()


def test_card_phase_settings_and_conditional_gate_fields(graph_browser):
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    inspector = page.locator(".graph-inspector")
    arch = page.locator("[data-phase=architect]")
    arch.get_by_role("button", name="Включить фазу Architect").click()
    for mode in ("off", "agent", "human"):
        arch.get_by_role("button", name="Гейт Architect · " + mode).click()
    arch.get_by_label("Когда запрашивать решение").select_option("on_findings")
    arch.get_by_label("Модель · Судья").select_option("fixture-judge")
    arch.get_by_label("Лимит повторов при отклонении").fill("4")
    expect(arch).to_contain_text("↺ Architect · лимит 4")
    inspector.get_by_role("button", name="Проверка результата").click()
    expect(inspector.get_by_label("Когда запрашивать решение")).to_have_value("on_findings")
    expect(inspector.get_by_label("Лимит повторов при отклонении")).to_have_value("4")
    review = page.locator("[data-phase=review]")
    review.get_by_label("Дублирование, %").fill("12")
    approve = page.locator("[data-phase=approve]")
    approve.get_by_role("button", name="Включить фазу Approve").click()
    trigger = approve.get_by_role("button", name="Approve · Затронут DDD Core")
    expect(trigger).to_have_count(0)
    approve.get_by_label("Участие человека").select_option("any_trigger")
    trigger.click()
    expect(trigger).to_contain_text("×")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    phases = app.settings.get_workflow(tid)["phases"]
    assert phases["architect"]["gate"]["reviewer_models"]["judge"] == "fixture-judge"
    assert phases["review"]["settings"]["thresholds"]["duplication"] == 12
    assert phases["approve"]["settings"]["triggers"] == ["ddd_core"]


def test_card_keyboard_steps_model_gate_and_responsive_layout(graph_browser):
    from playwright.sync_api import expect
    page, app, _, tid = graph_browser
    enrich = page.locator('.graph-node[data-phase="enrich"]')
    enrich.focus()
    enrich.press("l")
    architect = page.locator('.graph-node[data-phase="architect"]')
    expect(architect).to_be_focused()
    architect.press("ArrowLeft")
    enrich.press("j")
    step = page.get_by_role("button", name="Enrich · Исследование кода", exact=True)
    expect(step).to_be_focused()
    before = step.get_attribute("aria-pressed")
    step.press("Space")
    expect(step).to_have_attribute("aria-pressed", "false" if before == "true" else "true")
    step.press("k")
    expect(enrich).to_be_focused()
    enrich.press("g")
    page.locator(".graph-inspector").get_by_role("checkbox", name="Судья").check()
    expect(page.get_by_role("button", name="Гейт Enrich · agent")).to_be_visible()
    page.get_by_label("Модель фазы Enrich").select_option("fixture-judge")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    phase = app.settings.get_workflow(tid)["phases"]["enrich"]
    assert phase["model"] == "fixture-judge" and phase["gate"]["mode"] == "agent"
    assert phase["settings"]["code_research"] == (before == "false")
    for width in (360, 768, 1100):
        page.set_viewport_size({"width": width, "height": 840})
        viewport_width, content_width = page.locator(".pipeline-viewport").evaluate("node => [node.clientWidth, node.scrollWidth]")
        assert content_width <= viewport_width, (width, content_width, viewport_width)
        assert_map_geometry(page)
    viewport = page.locator(".pipeline-viewport")
    viewport.dispatch_event("wheel", {"ctrlKey": True, "deltaY": -60})
    reset = page.get_by_role("button", name="Сбросить масштаб карты")
    expect(reset).to_have_text("110%")
    assert_map_geometry(page)
    reset.click()
    expect(reset).to_have_text("100%")
    assert_map_geometry(page)
    assert viewport.evaluate("node => node.scrollWidth <= node.clientWidth")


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
      return [partial, past, active, reopened, graph.presetCommands().length, remaining, plan()];
    }""", factory_preset("fast"))
    assert result == ["on", "past", "running", "on", 0, "on", "past"]
    run_map = page.locator("#run-map")
    expect(run_map.locator(".timeline-edit-button")).to_have_count(0)
    expect(run_map.locator(".phase-option:enabled, .gate:enabled, select.model-badge")).to_have_count(0)

def test_per_reviewer_prompts_survive_tab_switch_and_reload(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, _ = graph_browser
    page.locator(".graph-node[data-phase=review]").locator(".phase-title").click()
    page.locator(".graph-inspector").get_by_label("Security", exact=True).check()
    page.locator(".graph-inspector").get_by_label("Correctness", exact=True).check()
    page.get_by_label("Перепроверять находки агентом Adversarial").check()
    page.locator(".graph-inspector").get_by_label("Модель · Adversarial").select_option("fixture-judge")
    page.locator(".graph-inspector").get_by_label("Модель · Security").select_option("fixture-executor")
    page.get_by_label("Фаза включена").check()
    expect(page.get_by_role("button", name="Review · Перепроверка Adversarial")).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".graph-node[data-phase=review]").get_by_label("Чистых раундов подряд")).to_have_value("2")
    for name in ("Security", "Correctness", "Adversarial"):
        page.get_by_label("Промпт · " + name, exact=True).fill("Отдельная инструкция " + name)
    page.get_by_role("button", name="Проверка результата", exact=True).click()
    page.get_by_label("Режим проверки").select_option("hybrid")
    page.locator(".graph-inspector").get_by_label("Судья", exact=True).check()
    page.get_by_label("Промпт · Судья").fill("Проверить заключения")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    page.reload()
    page.locator(".graph-node[data-phase=review]").locator(".phase-title").click()
    expect(page.locator(".graph-inspector").get_by_label("Модель · Adversarial")).to_have_value("fixture-judge")
    expect(page.locator(".graph-inspector").get_by_label("Модель · Security")).to_have_value("fixture-executor")
    for name in ("Security", "Correctness", "Adversarial"):
        expect(page.get_by_label("Промпт · " + name, exact=True)).to_have_value("Отдельная инструкция " + name)
    assert app.settings.prompt_snapshot(pid)["review"]["reviewer:judge"]["text"] == "Проверить заключения"

def test_empty_prompt_restores_version_and_human_gate_always_waits(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, _ = graph_browser
    page.locator(".graph-node[data-phase=plan]").locator(".phase-title").click()
    prompt = page.get_by_label("Промпт исполнителя")
    prompt.fill("Сохранённая версия")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    prompt.fill("  ")
    expect(page.get_by_text("Пустая версия не сохраняется.", exact=False)).to_be_visible()
    prompt.press("Tab")
    expect(prompt).to_have_value("Сохранённая версия")
    page.get_by_role("button", name="Проверка результата", exact=True).click()
    page.get_by_label("Режим проверки").select_option("human")
    expect(page.get_by_text("Решение человека запрашивается всегда.")).to_be_visible()
    expect(page.locator(".graph-inspector").get_by_label("Когда запрашивать решение")).to_have_count(0)
    page.get_by_role("button", name="Задачи", exact=True).click()
    assert len(app.settings.prompt_history(pid, "plan", "executor")) == 1


def test_card_prompt_versions_sync_with_inspector_and_snapshot(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, tid = graph_browser
    plan = page.locator("[data-phase=plan]")
    inspector = page.locator(".graph-inspector")
    plan.locator(".phase-prompts summary").click()
    # Enrich remains selected. The editor in Plan must still save a Plan prompt.
    expect(inspector.get_by_role("heading")).to_have_text("Enrich · Инспектор")
    card_prompt = plan.get_by_label("Промпт исполнителя", exact=True)
    card_prompt.fill("Составь спецификацию.")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    expect(card_prompt).to_be_focused()
    expect(plan.locator(".prompt-version")).to_contain_text("версия 1")
    plan.get_by_role("button", name="Открыть настройки Plan").click()
    copy = inspector.get_by_label("Промпт исполнителя", exact=True)
    expect(copy).to_have_value("Составь спецификацию.")
    copy.fill("Опиши границы.")
    expect(card_prompt).to_have_value("Опиши границы.")
    card_prompt.fill("Укажи критерии.")
    expect(copy).to_have_value("Укажи критерии.")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    expect(card_prompt).to_be_focused()
    prompts = app.settings.prompt_snapshot(pid)
    assert prompts["plan"]["executor"]["text"] == "Укажи критерии."
    assert prompts.get("enrich", {}).get("executor", {}).get("text") != "Составь спецификацию."
    review = page.locator("[data-phase=review]")
    review.get_by_role("button", name="Гейт Review · off").click()
    review.get_by_label("Correctness", exact=True).check()
    review.locator(".phase-prompts summary").click()
    judge = review.get_by_label("Промпт · Correctness", exact=True)
    expect(judge).to_have_count(1)
    judge.fill("Проверь контракт.")
    expect(inspector.get_by_label("Промпт · Correctness", exact=True)).to_have_value("Проверь контракт.")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    review.locator(".phase-prompts summary").click()
    expect(judge).to_have_count(0)
    page.reload()
    review.locator(".phase-prompts summary").click()
    expect(judge).to_have_value("Проверь контракт.")
    page.evaluate("""async ({config,prompts}) => {
      const {mountGraph} = await import('/static/graph.js');
      const host = document.body.appendChild(document.createElement('section'));
      host.id = 'history-prompts';
      mountGraph(host,{config,run:{status:'done',prompts}});
    }""", {"config": app.settings.get_workflow(tid), "prompts": prompts})
    past = page.locator("#history-prompts [data-phase=plan]")
    past.locator(".phase-prompts summary").click()
    historical = past.get_by_label("Промпт исполнителя", exact=True)
    expect(historical).to_have_value("Укажи критерии.")
    expect(historical).to_be_disabled()
    expect(past.locator(".prompt-version")).to_contain_text("версия " + str(prompts["plan"]["executor"]["version"]))
