"""Project workspace and story progress from persisted hierarchies and execution history."""
from threading import Thread
from urllib.parse import urlencode

from playwright.sync_api import expect, sync_playwright

from wf_composer import projects
from wf_composer.config import factory_preset
from wf_composer.engine_storage import dump, now, record
from wf_composer.server import create_server


def test_story_board_epic_progress_rework_navigation_and_draft(tmp_path):
    with create_server(tmp_path / "state", port=0) as server:
        project = projects.open_project(server.app.store, tmp_path / "repo", key="APP")
        task = projects.create_task(server.app.store, project["id"], "Авторизация")
        other = projects.create_task(server.app.store, project["id"], "Отчёты")
        stories = [{"id": "S1", "title": "Вход"}, {"id": "S2", "title": "Выход"}]
        server.app.engine.hierarchy.save(task["id"], [{"id": "E1", "title": "Доступ", "stories": stories}])
        state = {"task": task, "stories": stories, "artifacts": {}, "status": "running", "queue": []}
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

        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome")
                page = browser.new_page(viewport={"width": 1200, "height": 860})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(server.origin + "/#" + urlencode({"p": project["id"], "v": "tasks", "t": task["id"]}))
                expect(page.locator(".hierarchy-stories")).to_contain_text("Выход")
                expect(page.locator(".project-stat strong")).to_have_text(["02", "02", "80%"])
                expect(page.get_by_role("progressbar", name="Прогресс E1")).to_have_attribute("value", "80")
                page.get_by_role("button", name="Канбан", exact=True).click()
                expect(page.get_by_label("Колонка Завершено")).to_contain_text("Вход")
                expect(page.get_by_label("Колонка Verify")).to_contain_text("Ожидает решения")
                page.set_viewport_size({"width": 390, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                page.get_by_role("button", name="Эпики", exact=True).click()
                expect(page.get_by_label("Колонка Review")).to_contain_text("Доступ")
                expect(page.get_by_role("progressbar", name="Прогресс E1")).to_have_attribute("value", "80")
                page.reload()
                expect(page.get_by_role("button", name="Эпики", exact=True)).to_have_attribute("aria-pressed", "true")
                with server.app.store.transaction() as con:
                    state["queue"] = [{"phase": "build", "story_id": "S2"}]
                    state["status"] = "running"
                    record(con, "run", state, "phase_started")
                expect(page.get_by_label("Колонка Verify")).to_contain_text("Доступ", timeout=9000)
                expect(page.get_by_role("progressbar", name="Прогресс E1")).to_have_attribute("value", "70")
                with server.app.store.transaction() as con:
                    state["status"] = "stopped"
                    record(con, "run", state, "stopped")
                expect(page.locator(".project-task-select[aria-pressed=true]")).to_contain_text("Остановлена", timeout=9000)
                page.get_by_role("button", name="Показать стори").click()
                expect(page.get_by_role("button", name="Иерархия", exact=True)).to_have_attribute("aria-pressed", "true")
                expect(page.locator(".workspace-story-card").filter(has_text="Выход")).to_contain_text("Build · Остановлена")
                page.get_by_label("Добавить стори в E1").click()
                page.get_by_label("Название", exact=True).fill("Восстановление")
                page.get_by_role("button", name="Сохранить черновик").click()
                expect(page.locator(".hierarchy-stories")).to_contain_text("Восстановление", timeout=9000)
                saved = server.app.engine.hierarchy.get(task["id"])
                assert len(saved["draft"][0]["stories"]) == 3 and len(saved["accepted"][0]["stories"]) == 2
                page.locator(".project-task-select").filter(has_text=other["id"]).click()
                expect(page.get_by_role("heading", name="Разложите задачу на эпики")).to_be_visible()
                expect(page.locator(".project-detail")).not_to_contain_text("Восстановление")
                page.get_by_role("button", name="Доска задач", exact=True).click()
                expect(page.get_by_label("Проект на доске")).to_be_visible()
                expect(page.locator(".mon-card").filter(has_text=other["id"]).get_by_role("button", name="Файлы и diff")).to_be_visible()
                assert not errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()
