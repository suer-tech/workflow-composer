from playwright.sync_api import expect
from test_factory import UID, alerts
from test_ui_graph import graph_browser
from test_ui_factory import open_board


def test_factory_journal_navigation_and_deployment(graph_browser):
    page, app, pid, _ = graph_browser
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    alerts(app, pid)
    open_board(page)
    page.locator('.desktop-tab[data-view="journal"]').click()
    panel = page.locator(".fj")
    expect(panel).to_contain_text("Нет инцидентов")
    app.factory.notify(pid, "/trace " + UID)
    panel.get_by_text("Обновить").click()
    panel.locator(".fj-row").press("Enter")
    panel.get_by_text("Выкладка", exact=True).click()
    dialog = page.locator(".fj-modal")
    dialog.get_by_label("Компонент", exact=True).fill("worker")
    dialog.get_by_label("Подтверждённое состояние").select_option("not_deployed")
    dialog.get_by_label("Источник / ссылка").fill("operator")
    dialog.get_by_text("Сохранить").click()
    expect(dialog).to_have_count(0)
    expect(panel).to_contain_text("Не выложено")
    page.reload()
    expect(panel).to_contain_text("Не выложено")
    panel.get_by_text("← Инциденты").click()
    page.set_viewport_size(dict(width=390, height=844))
    expect(panel.locator(".fj-row")).to_have_count(1)
    assert panel.evaluate("e => e.scrollWidth<=e.clientWidth+1")
    panel.get_by_text("Workflow Quality").click()
    expect(panel).to_contain_text("Медиана")
    page.locator('.desktop-tab[data-view="graph"]').click()
    expect(panel).to_be_hidden()
    assert not errors
