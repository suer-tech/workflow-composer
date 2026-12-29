"""Exercise the installed module entry point via a normal Chrome session."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import threading
from queue import Queue
from urllib.parse import parse_qs, quote, urlsplit

from playwright.sync_api import expect, sync_playwright


@contextmanager
def local_server(data):
    proc = subprocess.Popen(
        [sys.executable, "-u", "-m", "wf_composer", "--port", "0", "--data-dir", str(data)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    lines = Queue()
    thread = threading.Thread(target=lambda: [lines.put(line) for line in proc.stdout], daemon=True)
    thread.start()
    try:
        line = lines.get(timeout=20)
        assert line.startswith("Workflow Composer: http://127.0.0.1:"), line
        yield line.split(" ", 2)[-1].strip()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        thread.join(timeout=5)
        proc.stdout.close()


def test_create_without_git_restore_project_commands_prompts_and_graph(tmp_path):
    data = tmp_path / "data"
    repo = tmp_path / "Проект с пробелами"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(locale="ru", viewport={"width": 1280, "height": 900})
        page_errors = []
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        with local_server(data) as url:
            page.goto(url)
            expect(page.get_by_role("heading", name="Предпросмотр · Standard SDD")).to_be_visible()
            page.locator("[data-phase=plan]").locator(".phase-title").click()
            expect(page.get_by_role("switch", name="Фаза Plan")).to_be_disabled()
            page.locator(".phase-close").click()
            page.keyboard.press("Control+k")
            page.get_by_role("searchbox", name="Поиск команд").fill("тему")
            page.keyboard.press("Enter")
            expect(page.locator("html")).to_have_class("paper-theme")
            page.reload()
            expect(page.locator("html")).to_have_class("paper-theme")
            page.get_by_role("button", name="Открыть проект", exact=True).click()
            folder = page.get_by_label("Папка проекта")
            expect(page.get_by_label("Ключ проекта")).to_have_count(0)
            page.get_by_text("Ввести путь вручную").click()
            folder.fill(str(tmp_path))
            choices = iter([None, str(repo)])
            page.route("**/api/project-folder", lambda route: route.fulfill(json={"path": next(choices)}))
            browse = page.get_by_role("button", name="Изменить папку: " + str(tmp_path), exact=True)
            browse.click()
            expect(browse).to_be_enabled()
            expect(folder).to_have_value(str(tmp_path))
            browse.click()
            expect(folder).to_have_value(str(repo))
            expect(page.get_by_role("button", name="Изменить папку: " + str(repo))).to_contain_text(repo.name)
            page.get_by_role("button", name="Открыть", exact=True).click()
            expect(page.get_by_role("dialog")).to_contain_text("Инициализировать Git?")
            page.get_by_role("button", name="Отмена", exact=True).click()
            expect(page.get_by_role("button", name="Добавить проект", exact=True)).to_be_visible()
            page.locator(".folder-heading").first.hover()
            page.locator(".folder-heading [aria-haspopup=dialog]").first.click()
            page.get_by_label("Название", exact=True).fill("Проверить <b>текст</b>")
            page.get_by_label("Описание", exact=True).fill("Второй абзац\nТретий абзац")
            page.get_by_role("button", name="Создать задачу", exact=True).click()
            expect(page.get_by_role("heading", name="Карта фаз")).to_be_visible()
            expect(page.locator(".preset-gallery button")).to_have_count(4)
            expect(page.locator(".preset-preview [data-lane=build]")).to_be_visible()
            expect(page.get_by_role("button", name="Запустить задачу")).to_be_disabled()
            page.get_by_role("button", name="Настроить вручную").click()
            expect(page.get_by_role("button", name="Запустить задачу")).to_be_enabled()
            route = parse_qs(urlsplit(page.url).fragment)
            assert route["v"] == ["graph"]
            expect(page.locator(".task-id")).to_have_text(route["t"][0])
            task = page.request.get(url + "api/tasks/" + quote(route["t"][0], safe="")).json()
            assert task["project_id"] == route["p"][0]
            assert task["prompt"] == "Проверить <b>текст</b>\n\nВторой абзац\nТретий абзац"
            expect(page.get_by_role("heading", name="Проверить <b>текст</b>")).to_be_visible()
            page.locator("[data-phase=build]").locator(".phase-title").click()
            page.get_by_role("switch", name="Фаза Build").click()
            page.locator(".phase-close").click()
            saved_hash = page.url.split("#", 1)[1]
            page.get_by_role("button", name="Настройки", exact=True).click()
            page.get_by_role("button", name="Настройки проекта", exact=True).click()
            page.get_by_role("button", name="Добавить команду").click()
            page.get_by_label("Язык", exact=True).fill("python")
            page.get_by_label("Команда и аргументы").fill('python\n-m\nunittest\nfile with spaces')
            page.get_by_role("button", name="Сохранить команду").click()
            expect(page.get_by_role("button", name="python · Тесты")).to_contain_text("file with spaces")
            page.get_by_label("Фаза", exact=True).select_option("plan")
            prompt = page.get_by_label("Текст промпта")
            expect(page.get_by_label("Сохранённая версия")).to_have_value("0")
            expect(prompt).to_be_enabled()
            builtin = prompt.input_value()
            assert "исполнимый план" in builtin
            prompt.fill("Проверь критерии")
            page.get_by_role("button", name="Сохранить версию").click()
            expect(page.get_by_label("Сохранённая версия")).to_have_value("1")
            prompt.fill("Уточни критерии")
            page.get_by_role("button", name="Сохранить версию").click()
            expect(page.get_by_label("Сохранённая версия")).to_have_value("2")
            page.get_by_label("Сохранённая версия").select_option("1")
            expect(prompt).to_have_value("Проверь критерии")
            page.get_by_label("Сохранённая версия").select_option("0")
            expect(prompt).to_have_value(builtin)
            page.get_by_label("Фаза", exact=True).select_option("review")
            expect(page.get_by_label("Роль", exact=True)).to_have_value("reviewer")
            page.get_by_label("Роль", exact=True).select_option("reviewer:test_completeness")
            expect(page.get_by_label("Сохранённая версия")).to_be_enabled()
            assert "конкретное утверждение" in prompt.input_value()
            assert not (repo / ".git").exists()
        with local_server(data) as url:
            page.goto(url + "#" + saved_hash)
            expect(page.locator("[data-phase=verify]")).to_contain_text("Build выключен")
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.locator("[data-phase=plan]")).to_be_visible()
            expect(page.locator(".topbar #project-picker, .topbar #current-task")).to_have_count(0)
            expect(page.locator('#project-tree [aria-pressed=true]')).to_have_attribute("data-id", route["t"][0])
            page.locator(".skip").focus()
            page.keyboard.press("Enter")
            expect(page.locator("main")).to_be_focused()
            assert page.url.endswith("#" + saved_hash)
            settings = page.get_by_role("button", name="Настройки проекта", exact=True)
            assert settings.bounding_box()["x"] + settings.bounding_box()["width"] <= 390
            (repo/"test_mixed.py").write_text("def test_example(): pass")
            settings.click()
            expect(page.get_by_label("Текст промпта")).to_be_visible()
            expect(page.locator(".auto-check")).to_have_count(1)
            expect(page.locator(".auto-check")).to_contain_text("ruff check")
            page.get_by_role("button", name="Вернуть автоподбор · Тесты · python").click()
            page.get_by_role("button", name="Вернуть автоподбор", exact=True).click()
            expect(page.locator(".auto-check")).to_have_count(2)
            expect(page.locator(".auto-check").first).to_contain_text("python -m pytest")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        browser.close()
        assert not page_errors

def test_workspace_board_to_command_center_and_back(tmp_path):
    with local_server(tmp_path / "state") as origin, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        headers = {"Origin": origin.rstrip("/"), "X-WF-Token": page.request.get(origin + "api/session").json()["token"]}
        project = page.request.post(origin + "api/projects", data={"path": str(tmp_path / "Atlas")}, headers=headers).json()
        endpoint = origin + "api/projects/" + project["id"] + "/tasks"
        page.request.post(endpoint, data={"prompt": "Другая запись"}, headers=headers)
        first = page.request.post(endpoint, data={"prompt": "Первая задача"}, headers=headers).json()
        page.goto(origin)
        search = page.locator(".project-tasks input[type=search]")
        search.fill("Первая")
        expect(page.locator(".project-task-select[aria-pressed=true]")).to_contain_text(first["id"])
        overview = parse_qs(urlsplit(page.url).fragment)
        page.get_by_role("button", name="Открыть пульт").click()
        expect(page.locator(".graph-node")).to_have_count(8)
        page.get_by_role("button", name="Logs", exact=True).click()
        page.get_by_role("tab", name="Diff", exact=True).click()
        page.get_by_role("button", name="Настройки", exact=True).click()
        page.get_by_role("button", name="Настройки проекта", exact=True).click()
        expect(page.get_by_label("Текст промпта")).to_be_visible()
        page.get_by_role("button", name="Вернуться в пульт").click()
        expect(page.get_by_role("tab", name="Diff", exact=True)).to_have_attribute("aria-selected", "true")
        page.keyboard.press("Control+k")
        page.get_by_role("searchbox", name="Поиск команд").fill("Фаза · Plan")
        page.keyboard.press("Enter")
        expect(page.locator("[data-lane=plan][data-editing]")).to_be_visible()
        expect(page.locator("[data-command-panel=diff]")).to_have_attribute("aria-selected","true")
        expect(page.get_by_role("tab",name="Phase Config")).to_have_count(0)
        page.locator(".phase-close").click()
        page.keyboard.press("?")
        expect(page.get_by_role("dialog", name="Горячие клавиши")).to_be_visible()
        page.keyboard.press("Escape")
        page.reload()
        page.get_by_role("button", name="Все задачи").click()
        expect(page.get_by_role("button", name="Открыть пульт")).to_be_visible()
        assert parse_qs(urlsplit(page.url).fragment) == overview
        expect(search).to_have_value("Первая")
        expect(page.get_by_role("button", name="Доска задач")).to_have_count(0)
        page.keyboard.press("Control+k")
        page.get_by_role("searchbox", name="Поиск команд").fill("Доска задач")
        expect(page.get_by_role("dialog")).to_contain_text("Совпадений нет.")
        page.keyboard.press("Control+k")
        expect(page.get_by_role("button", name="+ Добавить задачу", exact=True)).to_have_count(0)
        page.locator(".folder-heading").first.hover()
        page.locator(".folder-heading [aria-haspopup=dialog]").first.click()
        page.get_by_label("Название", exact=True).fill("Вторая задача")
        delayed_models = []
        page.route("**/api/models", lambda route: delayed_models.append(route))
        writes = []
        page.on("request", lambda r: writes.append(r) if r.method == "POST" and r.url.endswith("/config") else None)
        page.get_by_role("button", name="Создать задачу", exact=True).click()
        expect(page.get_by_role("heading", name="Вторая задача")).to_be_visible()
        expect(page.locator(".preset-gallery [aria-pressed=true]")).to_contain_text("Fast Track")
        expect(page.locator(".phase-actions select, .command-library select, [data-modules]")).to_have_count(0)
        expect(page.locator(".preset-preview [data-lane=build]")).to_be_visible()
        assert delayed_models
        delayed_models[0].continue_()
        page.locator('[data-source="p/deep"]').click()
        expect(page.locator(".preset-preview [data-lane=test_first]")).to_be_visible()
        page.locator('[data-source="p/review"]').click()
        expect(page.locator(".workflow-lane")).to_have_count(1)
        expect(page.locator(".preset-preview [data-lane=review]")).to_be_visible()
        assert not writes
        page.get_by_role("button", name="Применить к задаче").click()
        expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
        expect(page.locator("[data-phase=review] .phase-title")).to_be_visible()
        expect(page.locator(".preset-gallery")).to_be_hidden()
        assert len(writes) == 1 and writes[0].post_data_json["config"]["preset_name"] == "review"
        assert "setup=" not in page.url
        route = parse_qs(urlsplit(page.url).fragment)
        assert route["v"] == ["graph"] and route["t"] != overview["t"]
        expect(page.locator(".task-id")).to_have_text(route["t"][0])
        assert page.request.get(origin + "api/tasks/" + quote(route["t"][0], safe="")).json()["prompt"] == "Вторая задача"
        browser.close()


def exercise_demo(page):
    expect(page.locator("#session-label")).to_have_text("ДЕМО · В ПАМЯТИ")
    expect(page.locator(".project-stat strong")).to_have_text(["03", "08", "40%"])
    expect(page.locator(".project-task-select[aria-pressed=true]")).to_contain_text("TSK-024")
    expect(page.locator(".topbar #project-picker, .topbar #current-task")).to_have_count(0)
    orbit = page.locator('#project-tree .side-task[data-id="TSK-001"]')
    atlas = page.locator('#project-tree .side-task[data-id="TSK-024"]')
    orbit.click()
    expect(page.locator(".project-stat strong")).to_have_text(["01", "01", "40%"])
    expect(page.locator(".workspace-kanban")).to_contain_text("Панель состояния сервисов")
    atlas.click()
    edit = page.get_by_role("button", name="Story STR-01 · Модель данных и миграции")
    edit.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Редактировать STR-01").click()
    dialog.get_by_label("Название", exact=True).fill("Обновлённая Story")
    dialog.get_by_role("button", name="Сохранить черновик").click()
    expect(page.get_by_role("button", name="Story STR-01 · Обновлённая Story")).to_be_visible()
    page.get_by_role("button", name="Открыть пульт").click()
    expect(page.locator(".graph-node")).to_have_count(8)
    expect(page.locator(".task-stories")).to_contain_text("Обновлённая Story")
    page.get_by_label("Открыть настройки Build", exact=True).click()
    page.get_by_role("switch", name="Фаза Build").click()
    page.locator(".phase-close").click()
    expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
    page.get_by_role("button", name="Запустить задачу").click()
    expect(page.locator("#notice")).to_contain_text("в локальной сессии")
    page.get_by_role("button", name="Добавить проект", exact=True).click()
    expect(page.locator("#notice")).to_contain_text("Папки проектов открываются в локальной сессии")
    page.get_by_role("button", name="Все задачи").click()
    orbit.click()
    expect(page.locator(".workspace-kanban")).to_contain_text("Панель состояния сервисов")
    expect(page.locator(".workspace-kanban")).not_to_contain_text("Обновлённая Story")
    atlas.click()
    expect(page.get_by_role("button", name="Story STR-01 · Обновлённая Story")).to_be_visible()
    page.reload()
    expect(edit).to_be_visible()


def test_isolated_demo_from_local_session_and_legacy_links(tmp_path):
    with local_server(tmp_path / "demo-test") as origin, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(origin)
        page.get_by_role("button", name="Настройки", exact=True).click()
        expect(page.locator("#settings-menu")).to_be_visible()
        expect(page.locator("#settings-menu a:visible")).to_have_count(0)
        expect(page.locator("#open-settings .ui-icon")).to_have_count(1)
        requests = []
        page.on("request", lambda request: requests.append(request.url) if "/api/" in request.url else None)
        page.goto(origin + "?demo=1&view=kanban&project=atlas&task=TSK-024&story=STR-01&panel=log")
        exercise_demo(page)
        assert not requests
        page.get_by_role("button", name="Настройки", exact=True).click()
        page.get_by_role("link", name="Мои проекты").click()
        expect(page.get_by_role("button", name="Открыть проект", exact=True)).to_be_visible()
        assert page.request.get(origin + "api/projects").json() == []
        page.route("**/api/projects", lambda route: route.fulfill(status=503, json={"error": "API недоступен"}))
        page.reload()
        expect(page.get_by_role("button", name="Подключиться повторно")).to_be_visible()
        expect(page.locator("#notice")).to_have_text("API недоступен")
        expect(page.locator(".project-workspace")).to_have_count(0)
        browser.close()


def test_demo_hierarchy_preserves_unfinished_drafts_and_normalizes_on_accept(tmp_path):
    with local_server(tmp_path / "demo") as origin, sync_playwright() as pw:
        with pw.chromium.launch(channel="chrome") as browser:
            page = browser.new_page()
            page.goto(origin + "?demo=1#p=orbit&v=hierarchy&t=TSK-001")
            epic = page.get_by_label("ID Epic", exact=True)
            story = page.get_by_label("ID Story", exact=True)
            title = page.get_by_label("Название Epic", exact=True)
            description = page.get_by_label("Постановка Story", exact=True)
            save = page.get_by_role("button", name="Сохранить черновик")
            accept = page.get_by_role("button", name="Принять иерархию")
            epic.fill("  E  ")
            story.fill("  E  ")
            title.fill("")
            description.fill("  Текст  ")
            save.click()
            expect(page.get_by_text("Черновик сохранён.", exact=True)).to_be_visible()
            expect(epic).to_have_value("  E  ")
            expect(story).to_have_value("  E  ")
            expect(description).to_have_value("  Текст  ")
            title.fill("  Заголовок  ")
            accept.click()
            expect(page.get_by_text("ID «E» уже используется.")).to_be_visible()
            story.fill("")
            save.click()
            expect(page.get_by_text("Черновик сохранён.", exact=True)).to_be_visible()
            accept.click()
            expect(page.get_by_text("Заполните ID и название.")).to_be_visible()
            story.fill("  S  ")
            accept.click()
            expect(page.get_by_text("Иерархия принята.", exact=True)).to_be_visible()
            expect(epic).to_have_value("E")
            expect(story).to_have_value("S")
            expect(title).to_have_value("Заголовок")
            expect(description).to_have_value("Текст")
