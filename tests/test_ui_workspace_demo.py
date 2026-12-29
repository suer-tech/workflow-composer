"""Shared workspace usability in demo mode, without local Git prerequisites."""
from threading import Thread

import pytest
from playwright.sync_api import expect, sync_playwright

from wf_composer.server import create_server


@pytest.fixture
def demo_page(tmp_path):
    with create_server(tmp_path / "state", port=0) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width": 1337, "height": 889})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(server.origin + "/?demo=1#p=atlas&v=tasks&t=TSK-024")
                yield page
                assert not errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()


def test_input_preview_follows_story_and_shows_current_phase(demo_page):
    page = demo_page
    page.get_by_role("button", name="Открыть пульт").click()
    build = page.locator('[data-phase="build"] .phase-title')
    build.click()
    page.locator(".phase-context-toggle").click()
    panel = page.get_by_role("complementary", name="Контекст перехода")
    expect(panel.locator(".context-phase")).to_have_text("Build")
    expect(panel.locator(".context-role > span")).to_have_text(["SYSTEM","USER","TOOLS"])
    panel.get_by_text("Инструкции Workflow Composer",exact=True).click()
    expect(panel.locator("details[open] pre").first).to_contain_text("Workflow Composer saves")
    panel.get_by_role("button", name="Текст запроса").click()
    expect(panel.get_by_role("region",name="Результат фазы")).to_contain_text("implementation.md")
    assert panel.evaluate("""el => {
        const request = el.querySelector('.request-content');
        const result = el.querySelector('.phase-output');
        return request.clientHeight > innerHeight && [el, request, request.querySelector('pre')].every(node =>
            node.scrollHeight === node.clientHeight && node.scrollWidth === node.clientWidth) &&
            result.getBoundingClientRect().top >= request.getBoundingClientRect().bottom;
    }""")
    panel.get_by_role("button",name="Результат ↓").click()
    expect(panel.get_by_text("Ожидаемый результат",exact=False)).to_be_in_viewport()
    panel.get_by_role("button",name="К запросу ↑").click()
    expect(panel.get_by_role("button",name="Текст запроса")).to_be_in_viewport()
    expect(panel.locator("pre")).to_contain_text("Implement this story")
    expect(panel.locator("pre")).not_to_contain_text("Результаты Verify")
    expect(panel.locator("pre")).to_contain_text("You are a coding assistant running inside pi")
    expect(panel.locator("pre")).to_contain_text("[USER]")
    expect(panel.locator("pre")).to_contain_text("read_artifact")
    page.locator(".phase-close").click()
    page.get_by_role("button", name="Logs", exact=True).click()
    page.locator(".story-list summary").filter(has_text="STR-02").click()
    page.locator(".desktop-tab[data-view=graph]").click()
    build.click()
    page.locator(".phase-context-toggle").click()
    panel.get_by_role("button", name="Текст запроса").click()
    expect(panel.get_by_label("Story для запроса")).to_have_value("STR-02")
    expect(panel.locator("pre")).to_contain_text("API авторизации и сессии")
    expect(panel.locator("pre")).not_to_contain_text("STR-01")
    expect(panel).to_contain_text("Демонстрационный пример")
    panel.get_by_label("Story для запроса").select_option("STR-01")
    expect(panel.locator("pre")).to_contain_text("Модель данных и миграции")
    expect(page.locator(".story-list details[open]")).to_contain_text("STR-01")
    assert "story=STR-01" in page.url


def test_shared_board_shows_epics_and_stories_together(demo_page):
    page = demo_page
    expect(page.locator(".workspace-epic-card")).to_have_count(2)
    expect(page.locator(".workspace-story-card:not(.workspace-epic-card)")).to_have_count(6)
    expect(page.locator(".workspace-tree-summary")).to_have_text("2 Epic · 6 Story")
    expect(page.locator(".workspace-card-meta").first).not_to_contain_text("EPIC ·")


def test_desktop_tree_filters_and_phase_shortcut(demo_page):
    page = demo_page
    page.goto(page.url.split("#")[0])
    tree = page.locator("#project-tree")
    expect(tree.locator(".folder-toggle")).to_have_count(2)
    tree.get_by_role("button", name="Мониторинг сервисов").click()
    expect(page.locator(".workspace-kanban")).to_contain_text("Панель состояния сервисов")
    tree.locator('[data-id="TSK-024"]').click()
    page.get_by_label("Группировка карточек").select_option("status")
    expect(page.locator(".workspace-kanban-column")).to_have_count(4)
    expect(page.locator('[data-stage="review"]')).to_contain_text("API авторизации")
    page.get_by_label("Фильтр карточек").select_option("epic:EPIC-01")
    expect(page.locator(".workspace-story-card")).to_have_count(5)
    page.reload()
    expect(page.locator(".workspace-story-card")).to_have_count(5)
    page.get_by_label("Группировка карточек").select_option("phase")
    expect(page.locator(".workspace-kanban-column")).to_have_count(6)
    page.get_by_role("button", name="Свернуть панель").click()
    expect(tree).to_be_hidden()
    page.locator("#expand-sidebar").click()
    expect(tree).to_be_visible()
    page.get_by_role("button", name="Свернуть карту", exact=True).click()
    expect(page.locator(".phase-flow")).to_be_hidden()
    page.get_by_role("button", name="Показать карту", exact=True).click()
    page.locator('.station[data-phase-id="build"]').click()
    expect(page.locator('[data-lane="build"][data-editing]')).to_be_visible()
    expect(page.get_by_role("complementary", name="Контекст перехода")).to_be_hidden()
    page.locator(".phase-close").click()
    page.get_by_role("button", name="Все задачи").click()
    expect(page.get_by_label("Фильтр карточек")).to_have_value("epic:EPIC-01")
    expect(page.get_by_label("Группировка карточек")).to_have_value("phase")


def test_board_quick_create_and_journal(demo_page):
    page = demo_page
    expect(page.locator(".desktop-tab")).to_have_text(["Kanban","Workflow","Logs","Results"])
    for kind in ("Epic", "Story"):
        page.locator(".board-add summary").click()
        page.get_by_role("button", name="+ " + kind, exact=True).click()
        expect(page.get_by_role("dialog").get_by_label("Название", exact=True)).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog")).to_have_count(0)
    page.get_by_role("button", name="Logs", exact=True).click()
    expect(page.locator('[data-command-zone="inspector"]')).to_be_in_viewport()
    expect(page.get_by_role("tab", name="Live Log")).to_have_attribute("aria-selected", "true")
    expect(page.locator(".draft-map")).to_be_hidden()
    page.get_by_role("button", name="Results", exact=True).click()
    expect(page.locator(".mon-command-workspace")).to_be_hidden()
    expect(page.locator(".run-reports")).to_be_visible()
    page.reload()
    expect(page.locator(".run-reports")).to_be_visible()
    page.locator(".desktop-tab[data-view=graph]").click()
    expect(page.locator(".draft-map")).to_be_visible()
    expect(page.locator(".run-reports")).to_be_hidden()


def test_story_can_be_added_and_deleted_without_editing_epic(demo_page):
    page = demo_page
    page.get_by_role("button", name="Детали задачи", exact=True).click()
    dialog = page.locator("dialog.workspace-details")
    group = dialog.locator(".workspace-detail-group").filter(
        has=page.get_by_role("heading", name="Авторизация и пользователи", exact=True))
    group.get_by_role("button", name="+ Story", exact=True).click()
    dialog.get_by_label("Название", exact=True).fill("Новая проверка")
    dialog.get_by_role("button", name="Сохранить черновик", exact=True).click()
    story = page.get_by_role("button", name="Story STR-07 · Новая проверка", exact=True)
    expect(story).to_be_visible()
    story.click()
    expect(dialog.get_by_role("button", name="Удалить")).to_have_count(0)
    dialog.get_by_role("button", name="Редактировать STR-07", exact=True).click()
    dialog.get_by_role("button", name="Удалить Story", exact=True).click()
    confirmation = page.get_by_role("dialog", name="Удалить Story?", exact=True)
    confirmation.get_by_role("button", name="Отмена", exact=True).click()
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Удалить Story", exact=True).click()
    confirmation.get_by_role("button", name="Удалить", exact=True).click()
    expect(story).to_have_count(0)


def test_draft_guards_and_modal_style(demo_page):
    page = demo_page
    panel = page.locator("dialog[open]").first
    style = """node => [getComputedStyle(node).borderColor,
        getComputedStyle(node, '::backdrop').backgroundColor]"""
    page.locator(".folder-heading").first.hover()
    page.locator(".folder-heading [aria-haspopup=dialog]").first.click()
    creation = panel.evaluate(style)
    page.get_by_label("Название", exact=True).fill("Черновик")
    page.get_by_label("Описание", exact=True).fill("Нужно сохранить")
    page.keyboard.press("Escape")
    confirmation = page.locator(".workspace-confirm")
    assert confirmation.evaluate(style) == creation
    confirmation.get_by_text("Продолжить редактирование").click()
    expect(page.get_by_label("Описание", exact=True)).to_have_value("Нужно сохранить")
    panel.get_by_role("button", name="Отмена").click()
    confirmation.get_by_role("button", name="Закрыть без сохранения").click()
    page.get_by_role("button", name="Детали задачи").click()
    assert panel.evaluate(style) == creation
    expect(panel.get_by_role("button", name="Удалить")).to_have_count(0)
    panel.get_by_role("button", name="Редактировать EPIC-01").click()
    expect(panel.get_by_role("button", name="Удалить")).to_have_text("Удалить Epic")
    panel.get_by_label("Название", exact=True).fill("Мои изменения")
    panel.get_by_role("button", name="Редактировать STR-01").click()
    expect(panel.get_by_role("alert")).to_contain_text("Сохраните изменения")
    expect(panel.get_by_label("Название", exact=True)).to_have_value("Мои изменения")
    panel.get_by_role("button", name="Сохранить черновик").click()
    expect(page.get_by_role("button", name="Epic EPIC-01 · Мои изменения")).to_be_visible()


def test_project_navigation_belongs_to_selected_folder(demo_page):
    import re
    page=demo_page
    page.locator("#open-settings").click()
    for label in ("Задачи","Командный центр"):
        expect(page.locator("#settings-menu").get_by_role("button",name=label,exact=True)).to_have_count(0)
    page.keyboard.press("Escape")
    trigger=page.get_by_role("button",name="Разделы проекта · Orbit Console")
    expect(trigger).to_have_css("opacity","0")
    trigger.focus()
    page.keyboard.press("Enter")
    menu=page.locator("#project-menu-orbit")
    expect(menu).to_be_in_viewport(ratio=1)
    expect(menu.get_by_role("button",name="Задачи")).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(menu.get_by_role("button",name="Командный центр")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile("p=orbit&v=graph&t="))
    expect(menu).to_be_hidden()
    page.set_viewport_size({"width":390,"height":810})
    page.locator("#expand-sidebar").click()
    page.get_by_role("button",name="Разделы проекта · Atlas Platform").click()
    atlas=page.locator("#project-menu-atlas")
    expect(atlas).to_be_in_viewport(ratio=1)
    atlas.get_by_role("button",name="Задачи").click()
    expect(page).to_have_url(re.compile("p=atlas&v=tasks"))
    expect(page.locator("#expand-sidebar")).to_have_attribute("aria-expanded","false")


def test_sidebar_width_and_icon_actions(demo_page):
    page = demo_page
    page.set_default_timeout(6000)
    side, grip = page.locator("#sidebar"), page.locator("#sidebar-resize")
    expect(side.locator(".projects-heading")).to_have_text("Projects")
    search = side.locator("#open-commands")
    expect(search).to_have_accessible_name("Поиск задач и команд")
    expect(search).to_have_text("")
    search.click()
    expect(page.locator("#command-dialog")).to_be_visible()
    page.keyboard.press("Escape")
    original = side.bounding_box()["width"]
    x = grip.bounding_box()["x"] + 5
    page.mouse.move(x, 270)
    page.mouse.down()
    page.mouse.move(x + 75, 270, steps=4)
    page.mouse.up()
    wide = side.bounding_box()["width"]
    assert abs(wide - original - 75) < 1
    page.reload()
    expect(side).to_have_css("width", f"{wide:g}px")
    grip.press("ArrowRight")
    assert side.bounding_box()["width"] == wide + 10
    page.set_viewport_size({"width":390,"height":810})
    expect(grip).to_be_hidden()
    page.set_viewport_size({"width":1337,"height":889})
    grip.dblclick()
    assert side.bounding_box()["width"] == original


def test_sidebar_settings_menu_keyboard_and_mobile(demo_page):
    page=demo_page
    trigger=page.locator("#open-settings")
    menu=page.locator("#settings-menu")
    expect(menu).to_be_hidden()
    trigger.focus()
    page.keyboard.press("Enter")
    expect(menu.get_by_role("button",name="Настройки проекта")).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(menu.get_by_role("button",name="Аналитика")).to_be_focused()
    page.keyboard.press("Escape")
    expect(trigger).to_be_focused()
    page.set_viewport_size({"width":390,"height":810})
    page.locator("#expand-sidebar").click()
    trigger.click()
    expect(menu).to_be_in_viewport(ratio=1)
    menu.locator("#theme").click()
    expect(menu).to_be_visible()
    expect(page.locator("html")).to_have_class("paper-theme")
    menu.get_by_role("button",name="Модели",exact=True).click()
    expect(menu).to_be_hidden()
    expect(page.get_by_role("dialog",name="Модели и подключения")).to_be_visible()


def test_prompt_discard_on_escape_role_and_navigation(demo_page):
    page = demo_page
    page.get_by_role("button", name="Открыть пульт").click()
    page.get_by_role("button", name="Настройки", exact=True).click()
    page.get_by_role("button", name="Настройки проекта").click()
    prompt = page.get_by_label("Текст промпта")
    prompt.fill("Важная правка")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Продолжить редактирование").click()
    expect(prompt).to_have_value("Важная правка")
    role = page.locator("#project-tool").get_by_label("Роль", exact=True)
    role.select_option("reviewer")
    page.get_by_role("button", name="Продолжить редактирование").click()
    expect(role).to_have_value("executor")
    expect(prompt).to_have_value("Важная правка")
    for version in (1, 2):
        prompt.fill(f"Версия {version}")
        page.get_by_role("button", name="Сохранить версию").click()
        expect(page.get_by_label("Сохранённая версия")).to_have_value(str(version))
    prompt.fill("Ещё одна правка")
    page.get_by_label("Сохранённая версия").select_option("1")
    page.keyboard.press("Escape")
    expect(prompt).to_have_value("Ещё одна правка")
    expect(page.get_by_label("Сохранённая версия")).to_have_value("2")
    page.get_by_role("button", name="Вернуться в пульт").click()
    page.get_by_role("button", name="Закрыть без сохранения").click()
    expect(page.locator("#project-tool")).not_to_be_visible()
    page.get_by_role("button", name="Настройки", exact=True).click()
    page.get_by_role("button", name="Аналитика", exact=True).click()
    page.get_by_text("Тарифы моделей", exact=True).click()
    page.get_by_label("Название модели").fill("demo-model")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Продолжить редактирование").click()
    expect(page.get_by_label("Название модели")).to_have_value("demo-model")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Закрыть без сохранения").click()
    page.get_by_role("button", name="Все задачи").click()
    page.get_by_role("button", name="Настройки", exact=True).click()
    page.get_by_role("button", name="Настройки проекта").click()
    prompt.fill("Другая правка")
    page.locator(".folder-heading").first.hover()
    page.locator(".project-menu-trigger").first.click()
    page.get_by_role("button", name="Задачи", exact=True).click()
    page.get_by_role("button", name="Продолжить редактирование").click()
    expect(prompt).to_have_value("Другая правка")
    settings_url = page.url
    page.go_back()
    page.get_by_role("button", name="Продолжить редактирование").click()
    expect(prompt).to_have_value("Другая правка")
    expect(page).to_have_url(settings_url)


def test_board_keeps_completed_tasks_visible_and_remembers_mobile_stage(demo_page):
    page = demo_page
    page.set_viewport_size({"width": 1280, "height": 720})
    board = page.locator(".workspace-kanban")
    expect(board).to_be_visible()
    assert board.evaluate("b => b.scrollWidth <= b.clientWidth && b.getBoundingClientRect().bottom < 690")
    page.locator('[data-id="TSK-023"]').click()
    done = page.locator('[data-stage="done"] .workspace-story-card')
    expect(done).to_have_count(2)
    expect(done.last).to_be_in_viewport(ratio=1)
    page.set_viewport_size({"width": 390, "height": 844})
    expect(done.first).to_be_in_viewport(ratio=1)
    expect(page.locator(".project-tasks")).not_to_be_visible()
    page.get_by_role("button", name="Список задач").click()
    page.locator('[data-id="TSK-024"]').click()
    expect(page.locator(".workspace-kanban-column:visible")).to_have_attribute("data-stage", "build")
    page.get_by_role("button", name="Review 1").click()
    expect(page.locator(".workspace-kanban-column:visible")).to_have_attribute("data-stage", "review")
    page.reload()
    expect(page.locator(".workspace-kanban-column:visible")).to_have_attribute("data-stage", "review")
    page.get_by_role("button", name="Завершено 0").click()
    expect(page.locator(".workspace-kanban-column:visible")).to_contain_text("Нет карточек")
    page.get_by_role("button", name="Список задач").click()
    page.get_by_label("Поиск по ID или постановке").fill("TSK-023")
    page.locator('[data-id="TSK-023"]').click()
    expect(done.first).to_be_in_viewport(ratio=1)
    page.get_by_role("button", name="Открыть пульт").click()
    page.get_by_role("button", name="Все задачи").click()
    expect(done.first).to_be_in_viewport(ratio=1)
    assert "stage=done" in page.url and "q=TSK-023" in page.url
