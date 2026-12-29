import json
from playwright.sync_api import expect
from test_ui_graph import graph_browser, edit_phase, close_phase


def test_scope_choice_saved_and_applied(graph_browser):
    page, app, pid, tid = graph_browser
    lane = edit_phase(page,"enrich")
    lane.get_by_label("Судья",exact=True).check()
    lane.get_by_label("Спорные требования").select_option("human")
    close_phase(page,"enrich")
    expect(page.locator('[data-phase="enrich"] .phase-title')).to_be_visible()
    cfg=app.settings.get_workflow(tid)
    assert cfg["phases"]["enrich"]["settings"]["scope_decider"]=="human"
    for name,p in cfg["phases"].items():
        p["enabled"]=name=="enrich"
    cfg["phases"]["enrich"]["settings"].update(briefing=False,code_research=True)
    app.settings.save_workflow(tid,cfg)
    replies=iter(["# Основное требование\n- Опциональный отчёт\n- Проверка границы",
                  json.dumps(dict(verdict="pass",feedback="ok",scope=[
                      dict(text="- Опциональный отчёт",decision="keep",reason="Удобство"),
                      dict(text="- Проверка границы",decision="keep",reason="Требование")
                  ]))])
    app.engine.runner=lambda **kw:dict(text=next(replies),status="ok")
    rid=app.engine.start(tid,cfg)
    page.reload()
    choices=page.get_by_label("Ваше решение",exact=True)
    expect(choices).to_have_count(2,timeout=12000)
    choices.nth(0).select_option("drop")
    choices.nth(1).select_option("keep")
    page.get_by_role("button",name="Подтвердить решение").click()
    expect(page.locator(".mon-meta")).to_contain_text("Завершён",timeout=12000)
    assert app.engine.state(rid)["status"]=="done"
    page.get_by_role("button", name="Logs", exact=True).click()
    expect(page.locator(".mon-live-log")).to_contain_text("Оставлено 1 · исключено 1")

def test_finding_history_visible_in_logs_and_results(graph_browser):
    page, app, pid, tid = graph_browser
    cfg=app.workflow(tid)
    for name,p in cfg["phases"].items():
        p["enabled"]=name=="enrich"
    phase=cfg["phases"]["enrich"]
    phase["settings"].update(briefing=False,code_research=True,scope_decider="agent")
    phase["gate"].update(mode="agent", reviewers=["judge"])
    app.settings.save_workflow(tid,cfg)
    replies=iter(["# Заголовок\n- Важное требование\n- Лишний отчёт",
                  json.dumps(dict(verdict="pass",feedback="Лишний пункт",findings=True,
                                  finding_kind="substantive",scope_only=True,scope=[
                      dict(text="- Лишний отчёт",decision="drop",reason="Нет обоснования")
                  ]))])
    app.engine.runner=lambda **kw:dict(text=next(replies),status="ok")
    rid=app.engine.start(tid,cfg)
    page.reload()
    expect(page.locator(".mon-meta")).to_contain_text("Завершён",timeout=12000)
    assert app.engine.state(rid)["findings"][0]["status"]=="confirmed"
    page.get_by_role("button", name="Logs", exact=True).click()
    expect(page.locator(".journal-timeline")).to_contain_text("F001")
    page.get_by_role("button", name="Results", exact=True).click()
    panel=page.locator(".report-findings")
    panel.locator(":scope > summary").click()
    panel.locator("details summary").click()
    expect(panel.locator("li b")).to_have_text(["Открыто","Исправлено","Подтверждено"])
    expect(panel).to_contain_text("Лишний отчёт")
    expect(panel).to_contain_text("Активные · 0")
