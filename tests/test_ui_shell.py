"""Exercise the installed module entry point via a normal Chrome session."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import threading
from queue import Queue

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
            page.get_by_role("button", name="Открыть проект", exact=True).click()
            page.get_by_label("Папка проекта").fill(str(repo))
            page.get_by_label("Ключ проекта").fill("SHOP")
            page.get_by_role("button", name="Открыть", exact=True).click()
            expect(page.get_by_role("dialog")).to_contain_text("Инициализировать Git?")
            page.get_by_role("button", name="Отмена", exact=True).click()
            page.get_by_role("button", name="Новая задача").click()
            page.get_by_label("Постановка задачи").fill("Проверить <b>текст</b>\nВторой абзац")
            page.get_by_role("button", name="Создать задачу", exact=True).click()
            expect(page.get_by_role("heading", name="Карта фаз")).to_be_visible()
            expect(page.get_by_role("heading", name="Проверить <b>текст</b>")).to_be_visible()
            page.locator("[data-phase=build]").click()
            page.get_by_label("Фаза включена").uncheck()
            saved_hash = page.url.split("#", 1)[1]
            page.get_by_role("button", name="Настройки проекта", exact=True).click()
            page.get_by_role("button", name="Добавить команду").click()
            page.get_by_label("Язык", exact=True).fill("python")
            page.get_by_label("Команда и аргументы").fill('python\n-m\nunittest\nfile with spaces')
            page.get_by_role("button", name="Сохранить команду").click()
            expect(page.get_by_role("button", name="python · Тесты")).to_contain_text("file with spaces")
            page.get_by_label("Фаза", exact=True).select_option("plan")
            prompt = page.get_by_label("Текст промпта")
            prompt.fill("Проверь критерии")
            page.get_by_role("button", name="Сохранить версию").click()
            expect(page.get_by_label("Сохранённая версия")).to_have_value("1")
            prompt.fill("Уточни критерии")
            page.get_by_role("button", name="Сохранить версию").click()
            expect(page.get_by_label("Сохранённая версия")).to_have_value("2")
            page.get_by_label("Сохранённая версия").select_option("1")
            expect(prompt).to_have_value("Проверь критерии")
            assert not (repo / ".git").exists()
        with local_server(data) as url:
            page.goto(url + "#" + saved_hash)
            expect(page.locator("[data-phase=verify]")).to_contain_text("Build выключен")
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.locator("[data-phase=plan]")).to_be_visible()
            expect(page.get_by_label("Проект", exact=True)).to_have_value(
                page.locator("#project-picker option").get_attribute("value"))
            page.locator(".skip").focus()
            page.keyboard.press("Enter")
            expect(page.locator("main")).to_be_focused()
            assert page.url.endswith("#" + saved_hash)
            settings = page.get_by_role("button", name="Настройки проекта", exact=True)
            assert settings.bounding_box()["x"] + settings.bounding_box()["width"] <= 390
            settings.click()
            expect(page.get_by_label("Текст промпта")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        browser.close()
        assert not page_errors
