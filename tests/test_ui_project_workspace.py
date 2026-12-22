"""Browser coverage for the selected task's board, draft editor and run snapshots."""
from threading import Thread
from urllib.parse import urlencode

import pytest
from playwright.sync_api import expect, sync_playwright

from wf_composer import projects
from wf_composer.config import factory_preset
from wf_composer.engine_storage import dump, now, record
from wf_composer.server import create_server


@pytest.fixture
def workspace(tmp_path):
    with create_server(tmp_path / "state", port=0) as server:
        project = projects.open_project(server.app.store, tmp_path / "repo", key="APP")
        task = projects.create_task(server.app.store, project["id"], "Авторизация\nУправление доступом")
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome")
                context = browser.new_context(viewport={"width": 1200, "height": 860})
                page = context.new_page()
                errors = []
                context.on("weberror", lambda error: errors.append(str(error.error)))
                url = server.origin + "/#" + urlencode({"p": project["id"], "v": "tasks", "t": task["id"]})
                yield server, project, task, page, url
                assert not errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()


def test_mixed_columns_follow_rework_without_resetting_editor(workspace):
    server, project, task, page, url = workspace
    stories = [{"id": "S1", "title": "Вход"}, {"id": "S2", "title": "Выход"}]
    server.app.engine.hierarchy.save(task["id"], [
        {"id": "E1", "title": "Доступ", "stories": stories},
        {"id": "E2", "title": "Настройки", "stories": []},
    ])
    history_story = {"id": "S3", "title": "Прежняя Story", "description": "Сохранённое описание запуска"}
    state = {"task": task, "stories": [*stories, history_story], "artifacts": {}, "status": "running", "queue": []}
    stamp = now()
    with server.app.store.transaction() as con:
        con.execute("""INSERT INTO runs(run_id,task_id,project_id,workspace,status,revision,
            config_json,state_json,created_at,updated_at) VALUES('run',?,?,?,'running',0,?,?,?,?)""",
            (task["id"], project["id"], project["path"], dump(factory_preset("standard")), dump(state), stamp, stamp))
        state["queue"] = [{"phase": "build", "story_id": "S1"}]
        record(con, "run", state, "started", {"phases": ["build", "verify", "review"]})
        record(con, "run", state, "phase_started")
        con.executemany("""INSERT INTO events(run_id,task_id,story_id,phase,kind,payload,created_at)
            VALUES ('run',?,'S1','build','checkpoint','{}',?)""", [(task["id"], stamp)] * 1000)
        state["queue"] = [{"phase": "review", "story_id": "S1"}]
        record(con, "run", state, "phase_completed")
        state["queue"] = [{"phase": "verify", "story_id": "S2"}]
        state["status"] = "waiting"
        record(con, "run", state, "phase_started")

    page.goto(url)
    backlog = page.locator("[data-stage=backlog]")
    build = page.locator("[data-stage=build]")
    verify = page.locator("[data-stage=verify]")
    review = page.locator("[data-stage=review]")
    expect(backlog.locator(".workspace-story-card")).to_have_count(2)
    expect(backlog.locator(".workspace-story-card").nth(0)).to_contain_text("Настройки")
    expect(backlog.locator(".workspace-story-card").nth(1)).to_contain_text("Прежняя Story")
    expect(backlog.locator("header span")).to_have_text("2")
    expect(backlog.locator(".workspace-card-status")).to_have_count(0)
    expect(backlog.get_by_text("Выполнение", exact=True)).to_have_count(0)
    expect(backlog.get_by_role("progressbar")).to_have_count(2)
    expect(backlog.get_by_text("Epic · E2", exact=True)).to_have_count(0)
    epic_style = backlog.locator(".workspace-epic-card").evaluate(
        "(card) => [getComputedStyle(card).minHeight, getComputedStyle(card).borderLeftWidth]"
    )
    assert epic_style == ["156px", "3px"]
    expect(page.locator(".workspace-toolbar button")).to_have_text(["Детали задачи", "+ Epic", "+ Story"])
    expect(page.locator(".project-stat strong")).to_have_text(["01", "03", "53%"])
    expect(page.get_by_label("Колонка Завершено")).to_contain_text("Вход")
    expect(review.get_by_role("progressbar", name="Прогресс E1")).to_have_attribute("value", "80")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.get_by_role("button", name="Бэклог 2", exact=True).click()

    snapshot = backlog.get_by_role("button", name="Прежняя Story")
    snapshot.focus()
    page.keyboard.press("Enter")
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text(history_story["description"])
    expect(dialog.get_by_role("textbox")).to_have_count(0)
    expect(dialog.get_by_role("button", name="Сохранить черновик")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(snapshot).to_be_focused()

    page.get_by_role("button", name="Review 1", exact=True).click()
    review.get_by_role("button", name="Epic E1 · Доступ").click()
    dialog.get_by_role("button", name="Редактировать E1", exact=True).click()
    dialog.get_by_role("button", name="+ Story", exact=True).click()
    dialog.get_by_label("Название", exact=True).fill("Попытка занять ID из запуска")
    dialog.get_by_label("ID", exact=True).fill(history_story["id"])
    dialog.get_by_role("button", name="Сохранить черновик").click()
    expect(dialog.get_by_role("alert")).to_contain_text("ID уже есть")
    page.keyboard.press("Escape")
    confirm = page.get_by_role("dialog", name="Закрыть без сохранения?", exact=True)
    confirm.get_by_role("button", name="Продолжить редактирование").click()
    expect(dialog.get_by_label("Название", exact=True)).to_have_value("Попытка занять ID из запуска")
    dialog.get_by_role("button", name="Закрыть детали").click()
    confirm.get_by_role("button", name="Закрыть без сохранения").click()

    page.get_by_role("button", name="Verify 1", exact=True).click()
    verify.get_by_role("button", name="Выход").click()
    dialog.get_by_role("button", name="Редактировать S2", exact=True).click()
    dialog.get_by_label("ID", exact=True).fill(history_story["id"])
    dialog.get_by_role("button", name="Сохранить черновик").click()
    expect(dialog.get_by_role("alert")).to_contain_text("ID уже есть")
    assert server.app.engine.hierarchy.get(task["id"])["draft"] is None
    dialog.get_by_label("ID", exact=True).fill("S2")
    dialog.get_by_label("Описание", exact=True).fill("Редактирую во время возврата")
    with server.app.store.transaction() as con:
        state["queue"] = [{"phase": "build", "story_id": "S2"}]
        state["status"] = "running"
        record(con, "run", state, "phase_started")
    expect(build).to_contain_text("Выход", timeout=9000)
    expect(verify).to_contain_text("Доступ")
    expect(verify.locator("progress")).to_have_attribute("value", "70")
    expect(review.locator("header span")).to_have_text("0")
    expect(build.locator("header span")).to_have_text("1")
    expect(verify.locator("header span")).to_have_text("1")
    expect(dialog.get_by_label("Описание", exact=True)).to_have_value("Редактирую во время возврата")
    dialog.get_by_role("button", name="Сохранить черновик").click()
    expect(dialog).to_have_count(0)
    expect(build.get_by_role("button", name="Выход")).to_be_focused()
    page.get_by_role("button", name="Бэклог 2", exact=True).click()
    expect(snapshot).to_be_visible()
    page.get_by_role("button", name="Build 1", exact=True).click()
    page.reload()
    build.get_by_role("button", name="Выход").click()
    dialog.get_by_role("button", name="Редактировать S2", exact=True).click()
    expect(dialog.get_by_label("Описание", exact=True)).to_have_value("Редактирую во время возврата")
    saved = server.app.engine.hierarchy.get(task["id"])
    assert saved["draft"][0]["stories"][1]["description"] == "Редактирую во время возврата"
    assert saved["accepted"][0]["stories"][1]["description"] == ""
    assert page.request.get(server.origin + "/api/runs/run").json()["stories"][1] == stories[1]


def test_compact_map_counts_distinct_passes_and_final_review(workspace):
    server, project, task, page, url = workspace
    stories = [{"id": "S1", "title": "Вход"}, {"id": "S2", "title": "Выход"}]
    state = {"task": task, "stories": stories, "artifacts": {}, "status": "running", "queue": []}
    stamp = now()
    with server.app.store.transaction() as con:
        con.execute("""INSERT INTO runs(run_id,task_id,project_id,workspace,status,revision,
            config_json,state_json,created_at,updated_at) VALUES('run',?,?,?,'running',0,?,?,?,?)""",
            (task["id"], project["id"], project["path"], dump(factory_preset("standard")), dump(state), stamp, stamp))
        record(con, "run", state, "started", {"phases": ["build", "verify", "review"]})
        for phase, kind in [
            ("build", "phase_completed"), ("verify", "phase_completed"),
            ("build", "transition"), ("build", "phase_completed"), ("verify", "transition"),
            ("verify", "phase_completed"), ("review", "transition"), ("review", "phase_completed"),
            ("review", "transition"), ("review", "phase_started"),
        ]:
            state["queue"] = [{"phase": phase, "story_id": "S1"}]
            record(con, "run", state, kind)
    page.goto(url)
    for phase in ["build", "verify"]:
        expect(page.locator(f'.station[data-phase-id="{phase}"]')).to_contain_text("1/2")
    expect(page.locator('.station[data-phase-id="review"]')).to_contain_text("0/2")
    with server.app.store.transaction() as con:
        record(con, "run", state, "phase_completed")
    expect(page.locator('.station[data-phase-id="review"]')).to_contain_text("1/2", timeout=9000)


def test_task_epic_story_draft_crud_and_delete_confirmation(workspace):
    server, _, task, page, url = workspace
    hierarchy = server.app.engine.hierarchy
    hierarchy.save(task["id"], [
        {"id": "E1", "title": "Аудит", "stories": [{"id": "S1", "title": "Журнал входов"}]},
    ])
    accepted = hierarchy.get(task["id"])["accepted"]
    page.goto(url)
    page.get_by_role("button", name="Детали задачи", exact=True).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="+ Epic", exact=True).click()
    dialog.get_by_label("ID", exact=True).fill("E2")
    dialog.get_by_label("Название", exact=True).fill("Регистрация")
    dialog.get_by_label("Описание", exact=True).fill("Управление учётной записью")
    dialog.get_by_role("button", name="Сохранить черновик").click()
    backlog = page.get_by_label("Колонка Бэклог")
    epic = backlog.get_by_role("button", name="Регистрация")
    expect(epic).to_be_visible()
    epic.click()
    dialog.get_by_role("button", name="Редактировать E2", exact=True).click()
    dialog.get_by_role("button", name="+ Story", exact=True).click()
    dialog.get_by_label("Epic новой Story").select_option(label="E2 · Регистрация")
    dialog.get_by_label("Название", exact=True).fill("Подтверждение почты")
    dialog.get_by_label("Описание", exact=True).fill("Отправить код")
    dialog.get_by_role("button", name="Сохранить черновик").click()
    story = backlog.get_by_role("button", name="Подтверждение почты")
    expect(story).to_be_visible()

    page.get_by_role("button", name="Детали задачи", exact=True).click()
    expect(dialog).to_contain_text("Журнал входов")
    expect(dialog).to_contain_text("Регистрация")
    expect(dialog).to_contain_text("Подтверждение почты")
    disclosure = dialog.locator("details").filter(has=page.get_by_text("Подтверждение почты", exact=True))
    disclosure.locator("summary").click()
    expect(disclosure.get_by_text("Отправить код")).to_be_visible()
    expect(dialog.get_by_role("button", name="Редактор и утверждение")).to_be_visible()
    page.keyboard.press("Escape")

    epic.click()
    dialog.get_by_role("button", name="Редактировать E2", exact=True).click()
    expect(dialog).to_contain_text("Подтверждение почты")
    expect(dialog).not_to_contain_text("Журнал входов")
    expect(dialog.get_by_label("Описание", exact=True)).to_have_value("Управление учётной записью")
    dialog.get_by_label("Название", exact=True).fill("Профиль")
    dialog.get_by_label("ID", exact=True).fill("E2-new")
    dialog.get_by_role("button", name="Сохранить черновик").click()
    expect(backlog.get_by_role("button", name="Epic E2-new · Профиль")).to_be_focused()
    page.reload()
    expect(backlog.get_by_role("button", name="Профиль")).to_be_visible()
    story.click()
    dialog.get_by_role("button", name="Редактировать STR-01", exact=True).click()
    expect(dialog.get_by_label("Описание", exact=True)).to_have_value("Отправить код")
    dialog.get_by_role("button", name="Удалить Story").click()
    confirm = page.get_by_role("dialog", name="Удалить Story?", exact=True)
    confirm.get_by_role("button", name="Отмена", exact=True).click()
    expect(dialog.get_by_label("Название", exact=True)).to_have_value("Подтверждение почты")
    assert len(hierarchy.get(task["id"])["draft"][1]["stories"]) == 1
    dialog.get_by_role("button", name="Удалить Story").click()
    confirm.get_by_role("button", name="Удалить", exact=True).click()
    expect(dialog).to_have_count(0)
    expect(story).to_have_count(0)
    expect(page.get_by_role("button", name="Детали задачи", exact=True)).to_be_focused()
    backlog.get_by_role("button", name="Профиль").click()
    dialog.get_by_role("button", name="Редактировать E2-new", exact=True).click()
    dialog.get_by_role("button", name="Удалить Epic").click()
    confirm = page.get_by_role("dialog", name="Удалить Epic вместе со всеми его Story?", exact=True)
    confirm.get_by_role("button", name="Удалить", exact=True).click()
    expect(dialog).to_have_count(0)
    expect(backlog.get_by_role("button", name="Профиль")).to_have_count(0)
    saved = hierarchy.get(task["id"])
    assert saved["draft"] == accepted and saved["accepted"] == accepted


def test_kanban_description_layout_preserves_source_and_manual_edits(workspace):
    server, _, task, page, url = workspace
    hierarchy = server.app.engine.hierarchy
    text = ("Зависимости: S01. Файлы: src/app.v2.py, tests/check.py. "
            "Проверить версию 3.14, поля и `foo. Bar`; записать итог.  Проверка T01: сверить AC-03.\n"
            "R01: сохранить <button>как текст</button>.")
    hierarchy.save(task["id"], [
        {"id": "E1", "title": "Проверки", "description": "Собрать отчёт. Отправить итог.",
         "stories": [{"id": "S2", "title": "Результат", "description": text}]},
    ])
    page.goto(url)
    page.get_by_role("button", name="Epic E1 · Проверки").click()
    dialog = page.locator("dialog.workspace-details")
    expect(dialog.locator(".workspace-detail-group > .workspace-prose p")).to_have_count(2)
    dialog.get_by_role("button", name="Развернуть описания").click()
    files = dialog.locator(".workspace-files")
    expect(files.locator("div").first).not_to_be_visible()
    files.locator("summary").click()
    expect(files.locator("div").first).to_have_text("src/app.v2.py")
    expect(dialog.locator(".workspace-prose-label")).to_have_text(["Как проверить", "Открытые решения"])
    expect(dialog.locator(".workspace-prose button")).to_have_count(0)
    page.set_viewport_size({"width": 390, "height": 844})
    assert dialog.locator(".workspace-details-body").evaluate("el=>el.scrollWidth<=el.clientWidth")
    dialog.get_by_role("button", name="Редактировать S2").click()
    field = dialog.get_by_label("Описание", exact=True)
    assert "src/app.v2.py,\ntests/check.py.\n\nПроверить версию 3.14, поля и `foo. Bar`;\n" in field.input_value()
    dialog.get_by_role("button", name="Исходный вид").click()
    expect(field).to_have_value(text)
    dialog.get_by_role("button", name="По абзацам").click()
    field.fill(field.input_value().replace("записать", "отметить"))
    field.press("Control+End")
    field.press("Enter")
    field.press_sequentially("New line")
    dialog.get_by_role("button", name="Сохранить черновик").click()
    expect(dialog).to_have_count(0)
    saved = hierarchy.get(task["id"])["draft"][0]["stories"][0]
    assert saved["description"] == text.replace("записать", "отметить") + "\nNew line"


def test_stale_story_editor_preserves_other_tabs_save(workspace):
    server, _, task, page, url = workspace
    server.app.engine.hierarchy.save(task["id"], [
        {"id": "E", "title": "Профиль", "stories": [{"id": "S", "title": "Email"}]},
    ])
    second = page.context.new_page()
    for tab in (page, second):
        tab.goto(url)
        tab.get_by_label("Колонка Бэклог").get_by_role("button", name="Email").click()
        tab.get_by_role("button", name="Редактировать S", exact=True).click()
    first_editor = page.get_by_role("dialog")
    second_editor = second.get_by_role("dialog")
    first_editor.get_by_label("Название", exact=True).fill("Первая правка")
    second_editor.get_by_label("Название", exact=True).fill("Вторая правка")
    second_editor.get_by_role("button", name="Сохранить черновик").click()
    expect(second_editor).to_have_count(0)
    expect(page.locator(".workspace-kanban")).to_contain_text("Вторая правка", timeout=9000)
    with page.expect_response(lambda response: response.url.endswith("/hierarchy") and response.request.method == "POST") as result:
        first_editor.get_by_role("button", name="Сохранить черновик").click()
    assert result.value.status == 409
    expect(first_editor.get_by_role("alert")).to_contain_text("Иерархия изменилась")
    expect(first_editor.get_by_label("Название", exact=True)).to_have_value("Первая правка")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Закрыть без сохранения").click()
    expect(page.get_by_role("button", name="Story S · Вторая правка")).to_be_focused()
    hierarchy = server.app.engine.hierarchy.get(task["id"])
    assert hierarchy["draft"][0]["stories"][0]["title"] == "Вторая правка"
    assert hierarchy["accepted"][0]["stories"][0]["title"] == "Email"


def test_card_link_can_restore_a_story_named_task(workspace):
    server, _, task, page, url = workspace
    server.app.engine.hierarchy.save(task["id"], [
        {"id": "E", "title": "Доступ", "stories": [{"id": "task", "title": "Вход"}]},
    ])
    page.goto(url)
    page.get_by_role("button", name="Story task · Вход").click()
    page.reload()
    expect(page.get_by_role("dialog").get_by_role("heading", name="Вход", exact=True)).to_be_visible()
    page.goto(url + "&detail=task")
    expect(page.get_by_role("dialog").get_by_role("heading", name="Авторизация", exact=True)).to_be_visible()
