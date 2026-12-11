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


def test_shared_board_shows_epics_and_stories_together(demo_page):
    page = demo_page
    expect(page.locator(".workspace-epic-card")).to_have_count(2)
    expect(page.locator(".workspace-story-card:not(.workspace-epic-card)")).to_have_count(6)
    expect(page.locator(".workspace-board-legend")).to_contain_text("Epic")
    expect(page.locator(".workspace-board-legend")).to_contain_text("Story")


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
    dialog.get_by_role("button", name="Удалить STR-07", exact=True).click()
    confirmation = page.get_by_role("dialog", name="Удалить Story?", exact=True)
    confirmation.get_by_role("button", name="Отмена", exact=True).click()
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Удалить STR-07", exact=True).click()
    confirmation.get_by_role("button", name="Удалить", exact=True).click()
    expect(story).to_have_count(0)
