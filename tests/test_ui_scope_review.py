import json
from playwright.sync_api import expect
from test_ui_graph import graph_browser, edit_phase, close_phase


def test_scope_choice_saved_and_applied(graph_browser):
    page, app, pid, tid = graph_browser
    lane = edit_phase(page,"enrich")
    lane.get_by_label("Судья",exact=True).check()
    lane.get_by_label("Спорные требования").select_option("human")
    close_phase(page,"enrich")
    expect(page.locator('[data-edit-phase="enrich"][aria-expanded=false]')).to_be_visible()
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
    page.get_by_role("button",name="Live Log",exact=True).click()
    expect(page.locator(".mon-live-log")).to_contain_text("Оставлено 1 · исключено 1")
