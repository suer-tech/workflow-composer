from pathlib import Path
import json
import re

from playwright.sync_api import expect
from test_ui_graph import graph_browser
from test_ui_workspace_demo import demo_page


def create_factory(page):
    header=page.locator("#project-tree .folder-heading").first
    add=header.locator("[aria-haspopup=dialog]")
    expect(header.locator('[aria-label*="Intake"]')).to_have_count(0)
    expect(add).to_have_css("opacity","0")
    add.focus()
    expect(add).to_have_css("opacity","1")
    header.hover()
    add.click()
    d=page.locator("#dialog")
    d.get_by_label("Название",exact=True).fill("Контроль OCR")
    d.get_by_role("button",name="Фабрика",exact=True).click()
    expect(d.get_by_label("Название",exact=True)).to_have_value("Контроль OCR")
    d.get_by_label("Описание",exact=True).fill("Проверка полей документов")
    d.get_by_role("button",name="Создать фабрику").click()
    expect(page.locator(".flow-head h1")).to_have_text("Контроль OCR")
    expect(page.locator(".factory-link span")).to_have_text("Контроль OCR")
    expect(page.locator(".factory-board .phase-title").first).to_have_text("Intake")


def open_board(page):
    page.reload()
    page.locator(".workflow-lane .phase-title").first.wait_for()
    expect(page.locator("[data-phase=monitoring]")).to_have_count(0)
    page.locator("#project-tree .factory-link").first.click()
    expect(page.locator(".factory-board .phase-title").first).to_have_text("Intake")


def factory_tools(page):
    page.locator(".factory-nav").first.hover()
    page.locator(".factory-tools").first.click()
    return page.get_by_role("dialog",name="Инструменты фабрики")


def close_intake(dialog):
    apply=dialog.get_by_role("button",name="Применить к новым поступлениям")
    if apply.is_visible():
        apply.click()
    else:
        dialog.get_by_role("button",name="Сохранить и закрыть настройки Intake").click()
    expect(dialog).to_have_count(0)


def test_factory_open_project_map_import_export_and_check(graph_browser):
    page, app, pid, tid=graph_browser
    page.set_default_timeout(6000)
    errors=[]
    page.on("pageerror",lambda e: errors.append(str(e)))
    original=app.workflow(tid)
    create_factory(page)
    page.reload()
    expect(page.locator(".factory-link span")).to_have_text("Контроль OCR")
    page.locator(".folder-heading [aria-haspopup=dialog]").first.click()
    page.locator("#dialog").get_by_role("button",name="Фабрика",exact=True).click()
    expect(page.locator("#submit")).to_have_text("Открыть фабрику")
    page.locator("#cancel").click()
    page.locator("[data-lane=monitoring] .phase-title").click()
    dialog=page.get_by_role("dialog",name="Настройки Intake")
    expect(dialog.locator(".factory-tabs,.factory-intro,.factory-once,footer")).to_have_count(0)
    expect(dialog.locator(".timeline-group .workflow-steps > li")).to_have_count(6)
    expect(dialog.locator("h2")).to_have_text("Intake")
    dialog.get_by_text("Расписание и лимиты").click()
    dialog.get_by_label("Режим приёма").select_option("continuous")
    dialog.get_by_label("Интервал, мин").fill("45")
    close_intake(dialog)
    assert app.factory.state(pid)["options"]["interval"]==45
    page.locator(".lane-content [data-step=briefing]").click()
    editor=page.locator(".phase-dialog")
    editor.get_by_label("Брифинг",exact=True).uncheck()
    editor.locator(".phase-close").click()
    expect(editor).to_have_count(0)
    assert app.workflow(tid)==original
    assert not app.settings.project_workflow(pid)["phases"]["enrich"]["settings"]["briefing"]
    dialog=factory_tools(page)
    with page.expect_download() as downloaded:
        dialog.get_by_role("button",name="Скачать шаблон").click()
    data=json.loads(downloaded.value.path().read_text("utf8"))
    assert data["options"]["name"]=="Контроль OCR"
    assert data["options"]["description"]=="Проверка полей документов"
    expect(dialog.locator(".factory-about")).to_contain_text("Проверка полей документов")
    assert not data["config"]["phases"]["enrich"]["settings"]["briefing"]
    dialog.locator("input[type=file]").set_input_files(Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json")
    page.get_by_role("button",name="Импортировать",exact=True).click()
    expect(dialog.locator(".factory-note")).to_contain_text("Приём ожидает запуска")
    expect(dialog.locator(".factory-about summary")).to_have_text("Контроль OCR")
    dialog.get_by_label("Закрыть инструменты фабрики").click()
    page.locator("[data-lane=monitoring] [data-step=intake_action]").click()
    dialog=page.get_by_role("dialog",name="Настройки Intake")
    expect(dialog.get_by_label("По расписанию")).not_to_be_checked()
    expect(dialog.get_by_label("Источник",exact=True)).to_have_value("ocr")
    dialog.get_by_label("Приём уведомлений").uncheck()
    dialog.get_by_label("Источник",exact=True).select_option("project")
    dialog.locator("[data-intake-step=schedule] > .graph-field input").check()
    dialog.get_by_label("Действие по умолчанию").select_option("create")
    close_intake(dialog)
    app.engine.runner=lambda **request:dict(status="ok",text='{"summary":"Нет ошибок","findings":[]}')
    start=page.locator(".flow-head").get_by_role("button",name="Запуск",exact=True)
    expect(start).to_be_enabled()
    start.click()
    expect(page.locator(".flow-head")).to_contain_text("Пауза приёма")
    expect(page.locator("dialog[open]")).to_have_count(0)
    page.locator(".desktop-tabs").get_by_role("button",name="Logs").click()
    expect(page.locator(".factory-log")).to_contain_text("Нет ошибок",timeout=12000)
    assert not errors


def test_factory_demo_can_view_monitoring_without_background_access(demo_page):
    page=demo_page
    create_factory(page)
    page.locator("[data-lane=monitoring] .phase-title").click()
    dialog=page.locator("dialog.factory")
    expect(dialog.get_by_label("По расписанию")).to_be_enabled()
    dialog.get_by_label("По расписанию").check()
    expect(dialog.get_by_label("Интервал, мин")).to_be_visible()
    dialog.get_by_text("Условия приёма").click()
    expect(dialog.locator(".factory-hint")).to_contain_text("только в локальном Composer")
    expect(dialog.locator(".factory-tabs")).to_have_count(0)
    page.set_viewport_size({"width":390,"height":810})
    assert dialog.locator(".phase-dialog-scroll").evaluate("d=>d.clientWidth===d.scrollWidth")
    assert dialog.locator(".phase-context-toggle").evaluate("b=>b.getBoundingClientRect().right<=innerWidth")
    close_intake(dialog)
    expect(page.locator("[data-lane=monitoring] [data-step=schedule]")).to_be_visible()
    expect(page.locator(".flow-head").get_by_role("button",name="Запуск")).to_have_count(0)


def test_ocr_channels_and_enrich_agent(graph_browser, monkeypatch):
    from wf_composer import ocr_source
    page, app, pid, tid=graph_browser
    page.set_default_timeout(7000)
    monkeypatch.setattr(ocr_source,"connected",lambda *a:True)
    monkeypatch.setattr(ocr_source,"_read",lambda *a:[])
    profile=json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_text("utf8"))
    profile["options"]["mode"]="create"
    app.factory.save(pid,profile,importing=True)
    open_board(page)
    page.locator("[data-lane=monitoring] .phase-title").click()
    dialog=page.locator("dialog.factory")
    dialog.get_by_label("Режим приёма").select_option("continuous")
    dialog.get_by_label("По расписанию").check()
    expect(dialog.get_by_label("Приём уведомлений")).to_be_checked()
    close_intake(dialog)
    page.locator(".lane-content [data-step=ocr_agent]").first.click()
    editor=page.locator(".phase-dialog")
    if not editor.get_by_label("Задание агенту диагностики",exact=True).is_visible():
        editor.get_by_text("Агент диагностики",exact=True).first.click()
    sessions=editor.get_by_label("Сессии Enrich",exact=True)
    expect(sessions).to_have_value("continue")
    expect(editor.get_by_label("Модель агента диагностики",exact=True)).to_have_count(0)
    sessions.select_option("fresh")
    expect(editor.get_by_label("Модель агента диагностики",exact=True)).to_be_visible()
    sessions.select_option("continue")
    expect(editor.get_by_label("Модель агента диагностики",exact=True)).to_have_count(0)
    editor.get_by_label("Задание агенту диагностики",exact=True).fill("Отдели ошибку LLM от валидатора")
    editor.locator(".phase-close").click()
    expect(editor).to_have_count(0)
    assert not app.factory.phase(pid)["next_at"]
    page.locator(".flow-head").get_by_role("button",name="Запуск",exact=True).click()
    expect(page.locator(".flow-head")).to_contain_text("Пауза приёма")
    app.factory.notify(pid,"/trace 00000000-0000-4000-8000-000000000033")
    page.locator(".desktop-tabs").get_by_role("button",name="Logs").click()
    expect(page.locator(".factory-log")).to_contain_text("Создано задач · 1",timeout=8500)
    state=app.factory.state(pid)
    assert state["next_at"] and state["options"]["notifications"]
    assert app.workflow(state["tasks"][0]["task_id"])["phases"]["enrich"]["settings"]["ocr_prompt"]=="Отдели ошибку LLM от валидатора"


def test_first_phase_rules_preview_save_disable(graph_browser):
    page,app,pid,tid=graph_browser
    page.set_default_timeout(7500)
    profile=json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_text("utf8"))
    app.factory.save(pid,profile,importing=True)
    open_board(page)
    lanes=page.locator(".workflow-route .workflow-lane")
    expect(lanes.first).to_have_attribute("data-lane","monitoring")
    expect(lanes.first.locator(".phase-title")).to_have_text("Intake")
    expect(lanes.nth(1)).to_have_attribute("data-lane","enrich")
    expect(lanes.first.locator("[data-progress=passed]")).to_have_count(0)
    lanes.first.locator("[data-step=rules]").click()
    dialog=page.locator("dialog.factory")
    dialog.get_by_text("Формирование задачи",exact=True).click()
    dialog.get_by_role("button",name="Подставить пример").click()
    dialog.get_by_role("button",name="Проверить пример").click()
    expect(dialog.locator(".notice-preview")).to_contain_text("Заполнение полей")
    dialog.locator(".notice-list summary").first.click()
    dialog.get_by_label("Название задачи",exact=True).first.fill("Дефект {tag}")
    dialog.get_by_role("button",name="Проверить пример").click()
    expect(dialog.locator(".notice-preview")).to_contain_text("Дефект #OCR0001")
    assert not app.factory.state(pid)["checks"]
    close_intake(dialog)
    assert app.factory.export(pid)["options"]["rules"][0]["title"]=="Дефект {tag}"
    lanes.first.locator("[data-step=notifications]").click()
    dialog.get_by_role("switch",name="Фаза Intake").click()
    close_intake(dialog)
    expect(lanes.first).to_have_attribute("data-lane","enrich")
    expect(page.locator(".workflow-omitted [data-phase=monitoring]")).to_be_visible()


def test_intake_stage_navigation_and_rule_templates(graph_browser):
    page,app,pid,_=graph_browser
    page.set_default_timeout(5000)
    profile=json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_text("utf8"))
    app.factory.save(pid,profile,importing=True)
    open_board(page)
    lane=page.locator(".workflow-lane[data-lane=monitoring]")
    steps=lane.locator(".lane-content [data-step]")
    expect(steps).to_have_text(["Уведомления","Правила отбора","Формирование задачи","Автозапуск"])
    lane.locator(".phase-title").click()
    dialog=page.locator("dialog.factory")
    expect(dialog.locator("[data-intake-step]")).to_have_count(6)
    dialog.get_by_label("По расписанию").check()
    close_intake(dialog)
    expect(steps).to_have_text(["Уведомления","Мониторинг","Правила отбора","Формирование задачи","Автозапуск"])
    for step in ("notifications","schedule","intake_action","formation"):
        lane.locator(f"[data-step={step}]").click()
        target=dialog.locator(f"[data-intake-step={step}]")
        expect(target).to_be_focused()
        expect(target.locator(":scope > :first-child")).to_be_in_viewport()
        if step=="schedule":
            expect(dialog.get_by_label("По расписанию")).to_be_enabled()
            expect(dialog.get_by_label("Лимит за проверку")).to_be_visible()
            dialog.get_by_label("По расписанию").uncheck()
            dialog.get_by_text("Промпт мониторинга",exact=True).click()
            expect(dialog.get_by_label("Задание агенту",exact=True)).to_be_visible()
        if step!="formation":
            dialog.locator(".phase-close").click()
    selector=dialog.get_by_label("Для правила")
    selector.select_option("1")
    dialog.get_by_label("Название задачи",exact=True).fill("Отдельное название {tag}")
    dialog.get_by_label("Задание для Enrich",exact=True).fill("Проверь второй случай")
    dialog.get_by_role("button",name="Подставить пример").click()
    dialog.get_by_role("button",name="Проверить пример").click()
    expect(dialog.locator(".notice-preview")).to_contain_text("Отдельное название #OCR0001")
    dialog.locator("[data-intake-step=rules] > details > summary").click()
    dialog.locator(".notice-list summary").nth(1).click()
    dialog.get_by_role("button",name="Выше").click()
    expect(selector).to_have_value("0")
    dialog.locator(".phase-close").click()
    expect(dialog).to_have_count(0)
    saved=app.factory.state(pid)["options"]
    assert saved["rules"][0]["title"]=="Отдельное название {tag}"
    assert saved["rules"][0]["instructions"]=="Проверь второй случай"
    assert saved["rules"][1]==profile["options"]["rules"][0]
    assert saved["intake"]=="single" and not saved["enabled"] and saved["parallel"]==1


def test_intake_map_hides_disabled_steps_and_compacts_layout(graph_browser):
    page,app,pid,_=graph_browser
    page.set_default_timeout(6000)
    app.factory.save(pid,{"options":dict(intake="single",notifications=True,mode="launch")})
    open_board(page)
    lane=page.locator(".workflow-lane[data-lane=monitoring]")
    steps=lane.locator(".lane-content [data-step]")
    dialog=page.locator("dialog.factory")
    expect(steps).to_have_text(["Уведомления","Правила отбора","Формирование задачи","Автозапуск"])
    lane.locator(".phase-title").click()
    dialog.get_by_label("Приём уведомлений").uncheck()
    dialog.locator("[data-intake-step=schedule] > .graph-field").click()
    expect(dialog.get_by_label("Интервал, мин")).to_be_visible()
    dialog.get_by_text("Автозапуск",exact=True).click()
    dialog.get_by_label("Действие по умолчанию").select_option("create")
    close_intake(dialog)
    page.reload()
    expect(steps).to_have_text(["Мониторинг","Формирование задачи"])
    assert steps.evaluate_all("xs=>xs.map(el=>el.style.getPropertyValue('--step-index'))")==["0","1"]
    assert app.factory.phase(pid)["enabled"] and not app.factory.phase(pid)["receiving"]
    steps.first.click()
    expect(dialog.locator("[data-intake-step]")).to_have_count(6)
    dialog.get_by_label("По расписанию").uncheck()
    close_intake(dialog)
    expect(steps).to_have_count(0)
    expect(page.locator(".flow-head").get_by_role("button",name="Запуск")).to_be_disabled()
    lane.locator(".phase-title").click()
    dialog.get_by_label("Приём уведомлений").check()
    close_intake(dialog)
    expect(steps).to_have_text(["Уведомления","Правила отбора","Формирование задачи"])
    assert not app.factory.state(pid)["checks"]


def test_monitoring_switch_context_and_select_insets(graph_browser):
    page,app,pid,tid=graph_browser
    page.set_default_timeout(6500)
    profile=json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_text("utf8"))
    app.factory.save(pid,profile,importing=True)
    open_board(page)
    lane=page.locator(".workflow-lane[data-lane=monitoring]")
    lane.locator(".phase-title").click()
    dialog=page.locator(".factory.phase-dialog")
    toggle=dialog.get_by_role("switch",name="Фаза Intake")
    expect(toggle).to_be_checked()
    context=dialog.locator(".phase-side")
    expect(context).to_be_hidden()
    dialog.get_by_role("button",name="Контекст перехода").click()
    expect(context).to_contain_text("Заполнение полей")
    expect(context).to_contain_text("Запрос Enrich")
    assert context.bounding_box()["x"] > dialog.locator(".factory-content").bounding_box()["x"]
    context.get_by_label("Канал Intake").select_option("check")
    expect(context).to_contain_text("Полный запрос агента")
    expect(context).to_contain_text("Лимит находок 10")
    dialog.get_by_text("Расписание и лимиты",exact=True).click()
    dialog.get_by_label("Лимит за проверку").fill("7")
    expect(context).to_contain_text("Лимит находок 7")
    assert not app.factory.state(pid)["checks"]
    def arrows():
        assert page.locator("select:visible").evaluate_all("""rows=>rows.length>0 && rows.every(s=>{
            const css=getComputedStyle(s);
            return css.appearance==="none" && parseFloat(css.paddingRight)>=30 &&
              css.backgroundPosition.includes("10px") && css.backgroundImage!=="none";
        })""")
    arrows()
    page.locator("#theme").evaluate("b=>b.click()")
    arrows()
    page.set_viewport_size({"width":390,"height":810})
    tab=dialog.locator(".phase-context-toggle")
    tab.click()
    tab.click()
    expect(context.locator("header")).to_be_in_viewport()
    tab.click()
    page.set_viewport_size({"width":1280,"height":900})
    toggle.click()
    dialog.locator(".phase-close").click()
    omitted=page.locator(".workflow-omitted [data-phase=monitoring] button")
    expect(omitted).to_be_visible()
    assert not app.factory.phase(pid)["notifications"]
    omitted.click()
    expect(toggle).not_to_be_checked()
    toggle.click()
    dialog.locator(".phase-close").click()
    expect(lane).to_be_visible()
    assert app.factory.phase(pid)["notifications"] and app.factory.state(pid)["options"]["limit"]==7
    page.locator("[data-phase=enrich] .phase-title").click()
    arrows()


def test_factory_header_pauses_and_restarts_automatic_intake(graph_browser):
    page,app,pid,_=graph_browser
    page.set_default_timeout(6000)
    profile=json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_text("utf8"))
    profile["options"].update(intake="continuous",enabled=False)
    app.factory.save(pid,profile,importing=True)
    open_board(page)
    head=page.locator(".flow-head")
    pause=head.get_by_role("button",name="Пауза приёма")
    start=head.get_by_role("button",name="Запуск",exact=True)
    expect(start).to_be_visible()
    start.click()
    expect(pause).to_be_visible()
    pause.click()
    expect(start).to_be_visible()
    assert app.factory.phase(pid)["paused"]
    start.click()
    expect(pause).to_be_visible()
    assert not app.factory.phase(pid)["paused"]
    expect(page.locator("dialog[open]")).to_have_count(0)
    assert not app.factory.state(pid)["checks"]


def test_live_factory_board_and_archive(graph_browser):
    page,app,pid,_=graph_browser
    page.set_default_timeout(7000)
    errors=[]
    page.on("pageerror",lambda e: errors.append(str(e)))
    app.engine._launch=lambda rid:None
    from test_factory import setup_factory_repository
    setup_factory_repository(app,pid)
    f=app.factory
    profile=json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_text("utf8"))
    f.save(pid,profile,importing=True)
    open_board(page)
    root=page.locator(".factory-board")
    expect(root.locator(".flow-status")).to_have_count(0)
    header=root.locator(".flow-head")
    expect(header.locator(".flow-version-btn")).to_have_text("v"+str(f.board(pid)["versions"][0]["version"]))
    expect(header.locator(".flow-status, .flow-stats span")).to_have_count(0)
    expect(header.get_by_text("Пауза очереди")).to_have_count(0)
    expect(header.get_by_text("Intake",exact=True)).to_have_count(0)
    expect(page.locator("#sidebar .side-session #session-label")).to_have_text("Локально")
    expect(page.locator("#sidebar .side-bottom button:visible")).to_have_text([""])
    expect(page.locator("#open-settings")).to_have_accessible_name("Настройки")
    page.locator("#open-settings").click()
    expect(page.locator("#sidebar #theme")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#settings-menu")).to_be_hidden()
    help_button=page.locator("#open-help")
    assert help_button.evaluate("b=>b.getBoundingClientRect().right>innerWidth-32 && b.getBoundingClientRect().bottom>innerHeight-32")
    help_button.click()
    expect(page.locator("#help-dialog")).to_be_visible()
    page.locator("#close-help").click()
    reset=header.locator(".graph-map-tools button")
    expect(reset).to_have_count(0)
    viewport=root.locator(".timeline-viewport")
    viewport.dispatch_event("wheel",{"ctrlKey":True,"deltaY":-60})
    assert viewport.locator(".workflow-canvas").evaluate("el => el.style.zoom")=="1.1"
    expect(reset).to_have_count(0)
    viewport.dispatch_event("wheel",{"ctrlKey":True,"deltaY":60})
    root.locator("[data-step=intake_action]").click()
    queue=page.locator("dialog.factory .intake-queue")
    queue.get_by_text("Пауза очереди").click()
    expect(queue.get_by_text("Возобновить очередь")).to_be_visible()
    page.locator("dialog.factory .factory-close").click()
    page.reload()
    expect(header.locator(".flow-version-btn")).to_be_visible()
    assert f.state(pid)["queue_paused"]
    expect(header.get_by_text("Возобновить очередь")).to_have_count(0)
    expect(root.locator(".flow-alerts")).to_be_empty()
    root.locator("[data-step=intake_action]").click()
    queue.get_by_text("Возобновить очередь").click()
    expect(queue.get_by_text("Пауза очереди")).to_be_visible()
    page.locator("dialog.factory .factory-close").click()
    start=header.get_by_role("button",name="Запуск",exact=True)
    start.click()
    expect(page.locator("dialog[open]")).to_have_count(0)
    expect(root.locator(".flow-status")).to_have_text("Ожидает уведомления")
    assert not f.board(pid)["tasks"] and not f.state(pid)["checks"]
    page.reload()
    expect(root.locator(".flow-status")).to_have_text("Ожидает уведомления")
    app.route(["projects",pid,"factory-notify"],{},dict(notification="/trace 00000000-0000-4000-8000-000000000033"),True)
    expect(root.locator(".flow-status")).to_have_text("Приём завершён",timeout=8500)
    expect(root.locator(".flow-chip[data-status=running]")).to_have_count(1)
    first,=f.board(pid)["tasks"]
    tabs=root.locator(".desktop-tabs")
    expect(tabs.locator(".desktop-tab")).to_have_text(["Workflow","Journal","Logs","Results"])
    expect(tabs.get_by_role("button",name="Шаблоны",exact=True)).to_be_visible()
    tabs.get_by_role("button",name="Logs").click()
    expect(root.locator(".journal-filters")).to_be_visible()
    root.get_by_label("Источник журнала фабрики").select_option("intake")
    root.locator(".factory-log").get_by_text("Журнал запуска",exact=False).first.click()
    expect(root.locator(".journal-filters")).to_be_visible()
    tabs.get_by_role("button",name="Results").click()
    expect(root.locator(".run-reports .report-completion")).to_be_visible()
    page.reload()
    expect(root.locator(".run-reports")).to_be_visible()
    tabs.get_by_role("button",name="Workflow").click()
    expect(root.locator(".factory-map")).to_be_visible()
    start.click()
    expect(root.locator(".flow-status")).to_have_text("Ожидает уведомления")
    f.notify(pid,"/trace 00000000-0000-4000-8000-000000000034")
    expect(root.locator(".flow-chip[data-status=queued]")).to_have_count(1,timeout=8000)
    expect(header.get_by_text("Пауза очереди",exact=True)).to_have_count(0)
    root.locator("[data-step=intake_action]").click()
    queue.get_by_text("Пауза очереди").click()
    expect(queue.get_by_text("Возобновить очередь")).to_be_visible()
    page.locator("dialog.factory .factory-close").click()
    root.locator(".flow-version-btn").click()
    expect(page.locator("dialog.flow-versions")).to_contain_text("Применить к ожидающим · 1")
    page.locator("dialog.flow-versions").get_by_text("Закрыть").click()
    with app.store.transaction() as db:
        db.execute("UPDATE runs SET status='done' WHERE run_id=?", (first["run_id"],))
    expect(page.locator(".factory-archive")).to_contain_text("Archive · 1",timeout=8000)
    expect(header.get_by_role("button",name="История",exact=True)).to_have_count(0)
    expect(header.get_by_text("Возобновить очередь")).to_have_count(0)
    page.set_viewport_size({"width":390,"height":810})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    root.locator(".flow-chip").click()
    expect(page.locator(".command-center .task-id")).to_have_count(1)
    assert not errors


def test_factory_header_stays_compact_with_paused_queue_and_older_task(graph_browser):
    from wf_composer.config import factory_preset

    page, app, pid, _ = graph_browser
    app.settings.save_project_workflow(pid, factory_preset("review"))
    factory = app.factory
    factory.save(pid, dict(options=dict(notifications=True, mode="create")))
    factory.control(pid, dict(action="start"))
    factory.control(pid, dict(action="pause_queue"))
    factory.notify(pid, "Manual notification")
    app.settings.save_prompt(pid, "review", "executor", "Updated instruction")
    open_board(page)
    board = page.locator(".factory-board")
    expect(board.locator(".flow-version-btn")).to_have_text("v2")
    task = board.locator(".flow-chip[data-status=created]")
    expect(task).to_contain_text("v1")
    expect(board.locator(".flow-alerts")).to_be_empty()
    expect(board.locator(".flow-actions button")).to_have_text(["Пауза приёма"])
    task.click()
    expect(page.get_by_role("button", name="Запустить задачу")).to_be_enabled()


def test_factory_setup_highlight_moves_to_tests_without_reload(graph_browser):
    from test_factory import setup_factory_repository
    from wf_composer.engine_storage import now

    page, app, pid, _ = graph_browser
    app.engine._launch = lambda rid: None
    setup_factory_repository(app, pid)
    factory = app.factory
    profile = json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_text("utf8"))
    phase = profile["config"]["phases"]["test_first"]
    phase["enabled"] = True
    phase["settings"]["cfg"] = True
    factory.save(pid, profile, importing=True)
    factory.control(pid, {"action":"start"})
    factory.notify(pid, "/trace 00000000-0000-4000-8000-000000000031")
    task, = factory.board(pid)["tasks"]

    def stage(name):
        with app.store.transaction() as db:
            db.execute("""UPDATE runs SET revision=revision+1,phase='test_first',updated_at=?,
                state_json=json_set(state_json,'$.queue[0].active_stage',?) WHERE run_id=?""",
                (now(), name, task["run_id"]))

    stage("environment_setup")
    open_board(page)
    lane = page.locator(".factory-board [data-lane=test_first]")
    current = lane.locator("[data-run-state=running]")
    expect(current).to_have_attribute("data-step", "cfg")
    expect(lane.locator(".flow-chip")).to_have_attribute("data-help", re.compile("Подготовка окружения"))
    assert "Подготовка окружения" in current.get_attribute("data-help")
    stage("tests")
    expect(current).to_have_attribute("data-step", "tests", timeout=9500)
    expect(lane.locator("[data-preparing]")).to_have_count(0)


def test_factory_map_shows_only_possible_returns(graph_browser):
    from test_factory import setup_factory_repository
    from wf_composer.engine_storage import now
    from test_ui_graph import assert_return_geometry

    page, app, pid, _ = graph_browser
    app.engine._launch = lambda rid: None
    setup_factory_repository(app, pid)
    factory = app.factory
    profile = json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_text("utf8"))
    profile["config"]["phases"]["verify"]["settings"]["update_map"] = True
    factory.save(pid, profile, importing=True)
    open_board(page)
    arrow = page.locator('.factory-board .return-link[data-from="review"][data-to="verify"]')
    expect(arrow).to_have_attribute("data-state", "possible")
    expect(arrow).to_have_attribute("data-help", re.compile("Обновление карты ветвлений"))
    assert_return_geometry(page)
    assert page.locator(".factory-board .workflow-returns").evaluate("""svg=>{
        const ctx=document.createElement("canvas").getContext("2d");
        const amberDash=node=>{
            const style=getComputedStyle(node);
            ctx.fillStyle=style.stroke;
            ctx.fillRect(0,0,1,1);
            const [r,g,b]=ctx.getImageData(0,0,1,1).data;
            return style.strokeDasharray!=="none" && r>g && g>b;
        };
        const internal=[...svg.querySelectorAll(":scope > path")];
        return internal.length>0 && internal.every(amberDash) &&
            [...svg.querySelectorAll(".return-ink")].every(amberDash);
    }""")

    factory.control(pid, {"action":"start"})
    factory.notify(pid, "/trace 00000000-0000-4000-8000-000000000031")
    task, = factory.board(pid)["tasks"]
    with app.store.transaction() as db:
        events = [
            ("review", "review_route", {"route":"verify", "reason":"Карта неполна"}),
            ("review", "phase_rejected", {}),
            ("verify", "transition", {}),
        ]
        for phase, kind, payload in events:
            db.execute("""INSERT INTO events(run_id,task_id,story_id,phase,kind,payload,created_at)
                VALUES(?,?,'S1',?,?,?,?)""", (task["run_id"],task["id"],phase,kind,json.dumps(payload),now()))
        db.execute("UPDATE runs SET revision=revision+1,phase='verify',story_id='S1',updated_at=? WHERE run_id=?",
                   (now(),task["run_id"]))
    expect(page.locator(".factory-board [data-lane=verify] .flow-chip")).to_have_count(1,timeout=9500)
    expect(arrow).to_have_attribute("data-state", "possible")
    expect(page.locator(".return-link text, .return-ink:not([data-state=possible])")).to_have_count(0)
    assert "Карта неполна" not in json.dumps(factory.board(pid),ensure_ascii=False)
    for width in (390, 1640):
        page.set_viewport_size({"width":width,"height":920})
        assert_return_geometry(page)
    page.locator(".factory-board .timeline-viewport").dispatch_event("wheel",{"ctrlKey":True,"deltaY":-60})
    assert_return_geometry(page)


def test_ocr_factory_stage_prompts_are_visible_before_intake(graph_browser):
    from test_ui_graph import edit_phase, close_phase

    page, app, pid, _ = graph_browser
    page.set_default_timeout(12000)
    profile = json.loads((Path(__file__).parents[1] / "examples/ocr-monitoring.workflow.json").read_bytes())
    # No provider is needed for the preview.
    for phase in profile["config"]["phases"].values():
        phase["model"] = "cli/default"
        phase["gate"].update(model="cli/default", reviewer_models={})
    app.factory.save(pid, profile, importing=True)
    open_board(page)
    panel = page.get_by_role("complementary", name="Контекст перехода")
    request = panel.locator(".request-content")
    for phase in ("plan", "test_first", "build", "verify", "review"):
        editor = edit_phase(page, phase)
        editor.locator(".phase-context-toggle").click()
        role = "reviewer:correctness" if phase == "review" else "executor"
        instruction = profile["prompts"][phase][role]
        expect(request).to_contain_text(instruction)
        if phase == "build":
            expect(request).to_contain_text("Описание тестов")
            panel.get_by_label("Сценарий перехода").select_option("classification")
            expect(request).to_contain_text("Classify changes")
            expect(request).not_to_contain_text(instruction)
        if phase == "review":
            panel.get_by_label("Получатель запроса").select_option("test_completeness")
            expect(request).to_contain_text("конкретное утверждение")
            expect(request).not_to_contain_text(instruction)
        close_phase(page, phase)


def test_policy_is_explicit_and_queued_task_detects_start(graph_browser):
    page,app,pid,_=graph_browser
    page.set_default_timeout(10000)
    f=app.factory
    from wf_composer.config import factory_preset
    app.settings.save_project_workflow(pid,factory_preset("review"))
    f.save(pid,dict(options=dict(notifications=True)))
    open_board(page)
    expect(page.locator(".flow-head").get_by_text("Готовность",exact=True)).to_have_count(0)
    tools=factory_tools(page)
    tools.get_by_role("button",name="Готовность",exact=True).click()
    panel=page.get_by_role("dialog",name="Готовность фабрики")
    expect(panel).to_contain_text("Исполнители")
    panel.get_by_role("button",name="Закрыть").click()
    tools.get_by_label("Закрыть инструменты фабрики").click()
    step=page.locator("[data-lane=monitoring] .phase-title")
    step.click()
    dialog=page.locator("dialog.factory")
    dialog.locator("[data-intake-step=intake_action] summary").first.click()
    dialog.get_by_label("Действие по умолчанию").select_option("launch")
    expect(dialog.get_by_text("Применить к новым поступлениям")).to_be_visible()
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    assert f.state(pid)["options"]["mode"]=="create"
    step.click()
    dialog.locator("[data-intake-step=intake_action] summary").first.click()
    dialog.get_by_label("Действие по умолчанию").select_option("launch")
    close_intake(dialog)
    f.control(pid,dict(action="start"))
    f.control(pid,dict(action="pause_queue"))
    f.notify(pid,"first")
    queued=page.locator(".flow-chip[data-status=queued]")
    queued.click()
    expect(page.get_by_role("button",name="Запустить задачу")).to_be_visible()
    app.engine._launch=lambda rid:None
    f.control(pid,dict(action="resume_queue"))
    f.tick()
    rid=f.board(pid)["tasks"][0]["run_id"]
    page.wait_for_function("(id)=>location.hash.includes(id)",arg=rid)


def test_route_owner_only_changes_future_factory_tasks(graph_browser, monkeypatch):
    from test_ocr_gate import launch, diagnosis, PASS
    from test_factory_route import proposal
    from test_factory_reliability import finished
    from test_ui_graph import edit_phase, close_phase

    page, app, pid, _ = graph_browser
    page.set_default_timeout(9000)
    errors=[]
    page.on("pageerror",lambda exc:errors.append(str(exc)))
    _,rid,calls,_ = launch((app,pid),monkeypatch,
        [diagnosis(), PASS, proposal("model_error","no_defect"), dict(PASS,route="model_error")],
        downstream=("plan",))
    before = finished(app,rid)
    assert before["decision"]["kind"]=="factory_route"
    open_board(page)
    page.locator(".factory-board .lane-content [data-step=route]").first.click()
    editor=page.locator(".phase-dialog")
    selector=editor.get_by_label("Кто выбирает маршрут",exact=True)
    expect(selector).to_be_visible()
    expect(selector).to_have_value("inherit")
    selector.select_option("agent")
    expect(editor).to_contain_text("Судья решает")
    editor.locator(".phase-context-toggle").click()
    panel=page.get_by_role("complementary",name="Контекст перехода")
    panel.get_by_label("Сценарий перехода").select_option("route_gate")
    expect(panel.locator(".request-content")).to_contain_text("route_decision")
    close_phase(page,"enrich")
    saved=app.factory.export(pid)
    assert saved["config"]["phases"]["enrich"]["settings"]["route_decider"]=="agent"
    assert saved["options"]["automation"]=="manual"
    assert app.engine.state(rid)["decision"]==before["decision"]
    assert app.workflow(before["task_id"])["phases"]["enrich"]["settings"].get("route_decider","inherit")=="inherit"
    editor=edit_phase(page,"enrich")
    expect(editor.get_by_label("Кто выбирает маршрут",exact=True)).to_have_value("agent")
    assert len(calls)==4 and not errors


def test_ocr_review_preview_and_waiting_operator(graph_browser, monkeypatch):
    from test_ocr_gate import launch, diagnosis, PASS
    from test_ui_graph import edit_phase, close_phase

    page, app, pid, _ = graph_browser
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(10000)
    _, rid, calls, _ = launch((app,pid),monkeypatch,[diagnosis(),PASS])
    open_board(page)
    editor = edit_phase(page, "enrich")
    editor.locator(".phase-context-toggle").click()
    panel = page.get_by_role("complementary", name="Контекст перехода")
    panel.get_by_label("Сценарий перехода").select_option("ocr_gate")
    expect(panel.locator(".request-content")).to_contain_text("Проверь диагноз OCR")
    expect(panel.locator(".request-content")).to_contain_text("get_processing")
    expect(panel.locator(".request-content")).to_contain_text("get_model_calls")
    expect(panel.locator(".request-content")).to_contain_text("snapshot")
    expect(panel.locator(".request-content")).not_to_contain_text("Спорные требования")
    close_phase(page, "enrich")
    expect(page.locator(".flow-action[data-in-dashboard]")).to_be_hidden()
    page.locator(".df-side").get_by_role("button", name=re.compile("^К решению")).click()
    box = page.locator(".mon-decisions")
    expect(box).to_contain_text("Судья · Диагноз принят")
    expect(box).to_contain_text(PASS["feedback"])
    expect(box).to_contain_text("Diagnosis no_defect")
    expect(box).to_contain_text("Продолжить разбор")
    expect(box).to_contain_text("Повторить проверку диагноза")
    assert app.engine.state(rid)["decision"]["kind"] == "ocr_decision"
    assert len(calls)==2 and not errors


def test_task_intake_and_running_wave_are_scoped_to_the_selected_run(graph_browser):
    from test_factory import setup_factory_repository
    from wf_composer.engine_storage import now

    page, app, pid, _ = graph_browser
    app.engine._launch = lambda rid: None
    setup_factory_repository(app, pid)
    profile = json.loads((Path(__file__).parents[1] / "examples/ocr-monitoring.workflow.json").read_text("utf8"))
    settings = profile["config"]["phases"]["enrich"]["settings"]
    profile["config"]["phases"]["enrich"]["gate"].update(mode="agent", reviewers=["judge"])
    settings.update(ocr_agent=True, code_research=True, use_kb=True, briefing=False)
    factory = app.factory
    factory.save(pid, profile, importing=True)
    factory.control(pid, {"action":"start"})
    factory.notify(pid, "/trace 00000000-0000-4000-8000-000000000031")
    task, = factory.board(pid)["tasks"]
    with app.store.transaction() as db:
        db.execute("""UPDATE runs SET revision=revision+1,phase='enrich',updated_at=?,
            state_json=json_set(state_json,'$.queue[0].active_stage','gate',
                '$.queue[0].active_reviewer','judge','$.knowledge_reads',json('["rule"]'))
            WHERE run_id=?""", (now(), task["run_id"]))
    events = [
        dict(id=1, phase="enrich", kind="call_started", call=dict(stage="ocr_agent")),
        dict(id=2, phase="enrich", kind="call_started", call=dict(stage="research")),
        dict(id=3, phase="enrich", kind="phase_output"),
        dict(id=4, phase="enrich", kind="call_started", call=dict(stage="gate", agent="judge")),
    ]
    page.route("**/events?scope=map&after=*", lambda route: route.fulfill(json=events if route.request.url.endswith("=0") else []))
    open_board(page)
    board = page.locator(".factory-board")
    expect(board.locator("[data-progress=passed]")).to_have_count(0)
    wave = "e=>getComputedStyle(e,'::before').animationName"
    assert board.locator("[data-lane=enrich] [data-run-state=running]").evaluate(wave) == "step-wave"
    board.locator(".flow-chip").first.click()
    lane = page.locator(".workflow-lane[data-lane=monitoring]")
    expect(lane.locator("h4")).to_have_attribute("data-progress", "passed")
    assert lane.locator("[data-step][data-progress=passed]").evaluate_all("els=>els.map(e=>e.dataset.step)") == [
        "notifications", "rules", "formation", "intake_action"]
    expect(lane.locator("[data-run-state]")).to_have_count(0)
    rules = page.locator(".workflow-lane[data-lane=enrich] [data-step=use_kb]")
    expect(rules).to_have_attribute("data-progress", "passed")
    expect(rules).to_have_attribute("data-help", re.compile("с диагностики.*Прочитано по запросу · 1", re.S))
    assert rules.evaluate(wave) == "none"
    active = page.locator(".workflow-steps [data-run-state=running]")
    expect(active).to_have_attribute("data-step", "reviewer:judge")
    assert active.evaluate(wave) == "step-wave"
    page.emulate_media(reduced_motion="reduce")
    assert active.evaluate(wave) == "none"
    lane.locator("[data-step=rules]").click()
    dialog = page.get_by_role("dialog", name="Просмотр Intake")
    expect(dialog).to_contain_text("Уведомление прошло отбор")
    expect(dialog.locator("input,textarea,select")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator(".toggle-factory-view")).to_have_count(0)
    expect(page.locator("[data-station=monitoring]")).to_be_visible()
