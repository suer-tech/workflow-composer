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


def test_graph_build_dependencies_and_gate_role_settings(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, tid = graph_browser
    nodes = page.locator(".graph-node")
    assert nodes.evaluate_all("nodes => nodes.map(n => n.dataset.phase)") == [
        "enrich", "architect", "plan", "test_first", "build", "verify", "review", "approve"]
    page.locator('[data-phase=build]').click()
    enabled = page.get_by_label("Фаза включена")
    enabled.uncheck()
    for phase in ("verify", "review", "approve"):
        expect(page.locator(f'[data-phase={phase}]')).to_contain_text("Пропуск · Build выключен")
    enabled.check()
    expect(page.locator('[data-phase=verify]')).to_have_attribute("data-state", "on")
    page.locator('[data-phase=plan]').click()
    page.get_by_label("Движок планирования").select_option("openspec")
    page.get_by_label("Модель исполнителя").select_option("fixture-executor")
    page.get_by_label("Промпт исполнителя").fill("Сформируй спецификацию.")
    page.get_by_role("button", name="Проверка результата", exact=True).click()
    page.get_by_label("Режим проверки").select_option("hybrid")
    page.get_by_label("Модель · Судья", exact=True).select_option("fixture-judge")
    expect(page.get_by_label("Когда запрашивать решение")).to_have_count(0)
    expect(page.get_by_text("После Pass решение человека обязательно.")).to_be_visible()
    page.get_by_label("Промпт ревьюера").fill("Проверь критерии приёмки.")
    page.get_by_label("Лимит повторов при отклонении").fill("5")
    # Leave during the debounce window. The navigation must await the latest edit.
    page.get_by_role("button", name="Иерархия", exact=True).click()
    expect(page.locator("nav.tabs button.active")).to_have_text("Иерархия")
    page.get_by_role("button", name="Конструктор", exact=True).click()
    expect(page.locator("nav.tabs button.active")).to_have_text("Конструктор")
    page.locator('[data-phase=plan]').click()
    expect(page.get_by_label("Движок планирования")).to_have_value("openspec")
    expect(page.locator('[data-phase=plan]')).to_contain_text("↺ Plan · лимит 5")
    expect(page.locator(".graph-node[data-phase=plan]")).to_contain_text("Движок · OpenSpec")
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
    node.click()
    page.get_by_label("Фаза включена").check()
    page.get_by_role("button", name="Проверка результата", exact=True).click()
    for mode in ("agent", "hybrid", "off", "human"):
        page.get_by_label("Режим проверки").select_option(mode)
        expect(node).to_contain_text("Общее решение человека")
        expect(node).not_to_contain_text("лимит")
        expect(page.get_by_label("Лимит повторов при отклонении")).to_have_count(0)
        expect(page.get_by_label("Когда запрашивать решение")).to_have_count(0)
        if mode in ("agent", "hybrid"):
            expect(node).to_contain_text("Рекомендации · judge")
            expect(page.get_by_text("Заключения Pass и Reject", exact=False)).to_be_visible()
        else:
            expect(node).not_to_contain_text("Рекомендации")
            expect(page.get_by_text("Заключения Pass и Reject", exact=False)).to_have_count(0)


def test_conditional_human_review_is_specific_to_architect_hybrid(graph_browser):
    from playwright.sync_api import expect
    page, _, _, _ = graph_browser
    page.locator(".graph-node[data-phase=architect]").click()
    page.get_by_role("button", name="Проверка результата", exact=True).click()
    mode = page.get_by_label("Режим проверки")
    condition = page.get_by_label("Когда запрашивать решение")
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
    page.locator('[data-phase=build]').click()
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
    page.locator('[data-phase=plan]').click()
    engine = page.get_by_label("Движок планирования")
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
    verify.click()
    expect(page.locator(".graph-inspector")).to_be_focused()
    expect(page.get_by_role("heading", name="Verify · Инспектор")).to_be_in_viewport()
    page.get_by_role("button", name="К карте фаз").click()
    expect(verify).to_be_focused()
    expect(verify).to_be_in_viewport()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

def test_per_reviewer_prompts_survive_tab_switch_and_reload(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, _ = graph_browser
    page.locator(".graph-node[data-phase=review]").click()
    page.get_by_label("Security", exact=True).check()
    page.get_by_label("Correctness", exact=True).check()
    page.get_by_label("Перепроверять находки агентом Adversarial").check()
    page.get_by_label("Модель · Adversarial").select_option("fixture-judge")
    page.get_by_label("Модель · Security").select_option("fixture-executor")
    page.get_by_label("Фаза включена").check()
    expect(page.locator(".graph-node[data-phase=review]")).to_contain_text("Перепроверка · Adversarial")
    expect(page.locator(".graph-node[data-phase=review]")).to_contain_text("Чистых раундов подряд · 2")
    for name in ("Security", "Correctness", "Adversarial"):
        page.get_by_label("Промпт · " + name, exact=True).fill("Отдельная инструкция " + name)
    page.get_by_role("button", name="Проверка результата", exact=True).click()
    page.get_by_label("Режим проверки").select_option("hybrid")
    page.get_by_label("Судья", exact=True).check()
    page.get_by_label("Промпт · Судья").fill("Проверить заключения")
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    page.reload()
    page.locator(".graph-node[data-phase=review]").click()
    expect(page.get_by_label("Модель · Adversarial")).to_have_value("fixture-judge")
    expect(page.get_by_label("Модель · Security")).to_have_value("fixture-executor")
    for name in ("Security", "Correctness", "Adversarial"):
        expect(page.get_by_label("Промпт · " + name, exact=True)).to_have_value("Отдельная инструкция " + name)
    assert app.settings.prompt_snapshot(pid)["review"]["reviewer:judge"]["text"] == "Проверить заключения"

def test_empty_prompt_restores_version_and_human_gate_always_waits(graph_browser):
    from playwright.sync_api import expect
    page, app, pid, _ = graph_browser
    page.locator(".graph-node[data-phase=plan]").click()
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
    expect(page.get_by_label("Когда запрашивать решение")).to_have_count(0)
    page.get_by_role("button", name="Иерархия", exact=True).click()
    assert len(app.settings.prompt_history(pid, "plan", "executor")) == 1
