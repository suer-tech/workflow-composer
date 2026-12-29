"""Replay public log events without using a provider, server or private documents."""
from datetime import datetime, timedelta, timezone
import json

from playwright.sync_api import expect

from test_ui_graph import graph_browser


def event(kind, seconds, *, phase="enrich", call=None, story=None, **payload):
    time = datetime(2026, 1, 21, tzinfo=timezone.utc) + timedelta(seconds=seconds)
    return dict(kind=kind, created_at=time.isoformat(), phase=phase, task_id="t", story_id=story,
                payload=payload, call=call)


def invocation(key, stage, now, result, session, resumed=False):
    agent = "judge" if stage == "ocr_gate" else "executor"
    meta = dict(stage=stage, session=session, agent=agent, status="running", runtime="pi", resumed=resumed)
    return [
        event("call_started", now, call_id=key, call=meta),
        event("agent_message", now+1, call_id=key, text="Pi · get_trace", duration=None),
        event("agent_message", now+2, call_id=key, text="Pi · get_trace", duration=921),
        event("model_activity", now+3, call_id=key, receiving=True),
        event("context_usage", now+4, call_id=key, input_tokens=24),
        event("agent_message", now+5, call_id=key, text=json.dumps(result, ensure_ascii=False)),
        event("call_completed", now+6, call_id=key, call=dict(meta, status="ok")),
    ]


def new_journal(page):
    page.evaluate("""async () => {
      const {sessionJournal}=await import("/static/session-journal.js");
      const {logRow}=await import("/static/monitor.js");
      const log=document.createElement("section"),list=document.createElement("ol");
      log.className="mon-live-log";
      list.className="mon-list";
      log.append(list);
      document.body.replaceChildren(log);
      window.requests=[];
      const api=async route=>{
        window.requests.push(route);
        if(route.includes("/artifact?"))return {content:"## Результат\\n| Поле | Итог |\\n|---|---|\\n| a | <button> |"};
        return {request:{parts:[],response:"Ответ агента"}};
      };
      const journal=sessionJournal(log,list,{api,live:()=>true,openTask:id=>{window.openedTask=id;}},"/runs/test",logRow);
      let id=0;
      window.pushLog=rows=>journal.append(rows.map(e=>({...e,id:++id})),"");
    }""")
    return page.locator(".mon-live-log")


def test_ocr_history_shows_sources_and_comparison_without_tool_payloads(graph_browser):
    page, *_ = graph_browser
    actions, current, old = page.evaluate("""async () => {
      const {runHistory}=await import("/static/journal-history.js");
      const {comparisonText}=await import("/static/journal-text.js");
      const h=runHistory(), call={stage:"ocr_gate"};
      const emit=(kind,payload,link=call)=>h.add({event:{phase:"enrich",kind,payload},call:link});
      emit("call_started",{});
      emit("agent_message",{text:"Pi · get_model_calls"});
      emit("agent_message",{text:"Pi · get_model_calls",duration:20,ocr_read:{call:2,server_reads:1}});
      emit("agent_message",{text:"Запускаю чтение",tool:"get_document",duration:null});
      emit("agent_message",{text:"Загружено",tool:"get_document",duration:17,ocr_read:{page:3,server_reads:0}});
      emit("agent_message",{text:"OCR · find_similar",tool:"find_similar",ocr_read:{history:"stats",signal:"all",matches:4103,server_reads:1}});
      emit("agent_message",{text:"OCR · find_similar",tool:"find_similar",ocr_read:{history:"list",signal:"manual_review",matches:2,after:13,server_reads:1}});
      emit("agent_message",{text:"OCR · get_document",tool:"get_document",ocr_read:{ref:15,server_reads:1}});
      emit("call_completed",{});
      emit("agent_message",{text:"OCR · get_trace",ocr_read:{snapshot:0,server_reads:0}},null);
      return [h.groups[0].rows[0].actions,comparisonText({similar:{available:true,read:9,compared:9,
        matching:0,different:9,filled:2,presence:{absent:7}}}),
        comparisonText({similar:{available:true,compared:0,matching:0,unreadable:9}})];
    }""")
    assert len(actions)==6 and not any(a["pending"] for a in actions)
    assert "вызов №2 · сервер" in actions[0]["text"]
    assert "стр. 4 · из памяти" in actions[1]["text"] and actions[1]["duration"]==17
    assert "Сводка по истории OCR · обработок 4103" in actions[2]["text"]
    assert "задача сверки · после ref 13 · обработок 2" in actions[3]["text"]
    assert "ref 15 · сервер" in actions[4]["text"]
    assert "снимок №0 · из памяти" in actions[5]["text"]
    assert "0 из 9" in current and "отличаются 9" in current and "JEV не нашёл значение у 7" in current
    assert "пропущено при прежнем сравнении 9" in old and "0 из 0" not in old


def test_follow_up_decisions_and_task_link(graph_browser):
    page, *_ = graph_browser
    log = new_journal(page)
    votes = [dict(id="f1", decision="create", reason="Повторяется на новой версии"),
             dict(id="f2", decision="skip", reason="Покрыто основной задачей")]
    checked = [dict(votes[0], title="Сбой записи"), dict(votes[1], title="Валидация")]
    page.evaluate("pushLog", [
        event("started", 0), event("phase_started", 1),
        *invocation("judge", "route_gate", 2, {"verdict":"pass","follow_ups":votes}, "one"),
        event("route_checked", 9, review="pass", follow_ups=checked),
        event("route_selected", 10, route="already_fixed", outcome="close_case", decided_by="agent",
              follow_ups=[dict(checked[0], status="created", task_id="child"), checked[1]]),
        event("follow_up", 11, task_id="child", source_task_id="t", status="created", title="Сбой записи"),
        event("follow_up", 12, status="queue_full", title="Ещё один дефект"),
    ])
    timeline = log.locator(".journal-timeline")
    judge = timeline.locator(".trace-step[data-stage=route_gate]")
    judge.locator("summary").first.click()
    expect(judge.locator(".trace-body")).to_contain_text("Выделить в задачу · Сбой записи · Повторяется")
    assert judge.locator(".trace-body").inner_text().count("Сопутствующие дефекты") == 1
    timeline.get_by_label("Тип шага").select_option("decision")
    decision = timeline.locator(".trace-step[data-kind=route_selected]")
    decision.locator("summary").click()
    expect(decision.locator(".trace-body")).to_contain_text("Не выделять · Валидация · Покрыто основной задачей")
    follow_ups = timeline.locator(".trace-step[data-kind=follow_up]")
    expect(follow_ups.locator(".trace-badge")).to_have_text(["Создана задача","Очередь заполнена, задача не создана"])
    follow_ups.get_by_role("button", name="Открыть задачу").click()
    assert page.evaluate("window.openedTask") == "child"


def test_timeline_preserves_ocr_rounds_decisions_and_open_rows(graph_browser):
    page, *_ = graph_browser
    log = new_journal(page)
    page.evaluate("pushLog", [
        event("started", 0), event("phase_started", 1),
        *invocation("a", "ocr_agent", 2, {"verdict":"no_defect","summary":"Проверка штатная."}, "one"),
        event("ocr_diagnosis", 9, verdict="no_defect"),
        *invocation("b", "ocr_gate", 10, {"verdict":"reject", "feedback":"Нужна сверка <script>."}, "two"),
        event("ocr_review", 17, verdict="reject", round=1),
        event("ocr_revision", 18, round=2),
        *invocation("c", "ocr_agent", 19, {"verdict":"uncertain","summary":"Причина не установлена."}, "one", True),
        event("ocr_diagnosis", 26, verdict="uncertain"),
        *invocation("d", "ocr_gate", 27, {"verdict":"pass","feedback":"Остался вопрос.", "findings":True}, "three"),
        event("ocr_review", 34, verdict="pass", round=2),
        dict(event("waiting", 35), payload={"decision_id":"q","kind":"ocr_decision","prompt":"Продолжить?"}),
    ])
    timeline = log.locator(".journal-timeline")
    expect(timeline.locator(".trace-overview")).to_contain_text("Ждёт решения")
    expect(timeline.locator(".trace-badge")).to_have_text([
        "Дефект не подтверждён","На доработку","Недостаточно данных","Принято с замечаниями","Ждёт решения"])
    expect(timeline.locator(".trace-step")).to_have_count(5)
    expect(timeline.locator("script")).to_have_count(0)
    expect(timeline).not_to_contain_text("Pi · get_trace")
    step = timeline.locator(".trace-step").nth(1)
    step.locator(".trace-more > summary").click()
    expect(step.locator(".trace-body")).to_contain_text("Нужна сверка <script>.")
    step.get_by_text("Действия · 1").click()
    expect(step).to_contain_text("921 мс")
    page.evaluate("pushLog", [
        event("decision", 100, decision_id="q", action="recheck_ocr"),
        *invocation("e", "ocr_gate", 101, {"verdict":"pass", "feedback":"Проверено."}, "four"),
        event("ocr_review", 108, verdict="pass", round=3),
        event("artifact", 109, name="context.md", path="task/context.md"),
        event("phase_completed", 110),
        event("transition", 111, phase="test_first", story="t"),
        dict(event("waiting", 112, phase="test_first", story="t"),
             payload={"decision_id":"z","kind":"check_scope","prompt":"Выберите проверки."}),
    ])
    expect(step.locator(".trace-tools")).to_have_attribute("open", "")
    expect(timeline.locator(".trace-overview")).to_contain_text("Test-First · Ждёт решения")
    expect(timeline).to_contain_text("Ожидание · 1 мин 5 с")
    expect(timeline).to_contain_text("Повторная проверка диагноза")
    expect(timeline).to_contain_text("Сессия 1 · продолжение")
    assert page.evaluate("requests") == []
    timeline.locator(".trace-artifact summary").click()
    expect(timeline.locator("table td").last).to_have_text("<button>")
    expect(timeline.locator("table button")).to_have_count(0)
    step.get_by_text("Запрос и ответ").click()
    expect(log.locator(".journal-modes")).to_be_visible()
    log.get_by_role("button", name="← К шагу №2").click()
    expect(step.locator(".trace-tools")).to_have_attribute("open", "")
    assert page.evaluate("requests") == ["/runs/test/artifact?path=task%2Fcontext.md", "/runs/test/context"]
    log.get_by_label("Этап журнала").select_option("ocr_gate")
    expect(timeline.locator(".trace-step")).to_have_count(3)
    expect(timeline.locator(".trace-overview")).to_be_hidden()
    log.get_by_role("button", name="Сбросить").click()
    expect(timeline.locator(".trace-group")).to_have_count(2)
    expect(timeline.locator(".trace-group > summary").first).to_contain_text("ожидание 1 мин 5 с")
    log.get_by_label("Тип шага").select_option("issues")
    expect(timeline.locator(".trace-step")).to_have_count(1)
    expect(timeline).to_contain_text("На доработку")
    log.get_by_label("Тип шага").select_option("decision")
    expect(timeline.locator(".trace-step")).to_have_count(2)
    log.get_by_label("Тип шага").select_option("files")
    expect(timeline.locator(".trace-artifact")).to_have_count(1)
    log.get_by_role("button", name="Сбросить").click()
    page.set_viewport_size({"width":390, "height":780})
    assert log.evaluate("e=>e.scrollWidth<=e.clientWidth")


def test_timeline_closed_run_has_no_invented_review_or_pending_action(graph_browser):
    page, *_ = graph_browser
    log = new_journal(page)
    page.evaluate("pushLog", [
        event("started", 0), event("phase_started", 1),
        *invocation("a", "ocr_agent", 2, {"verdict":"no_defect","summary":"Штатно."}, "one"),
        event("ocr_diagnosis", 9, verdict="no_defect"),
        dict(event("waiting", 10),payload={"decision_id":"q","kind":"ocr_decision","prompt":"Закрыть?"}),
        event("decision", 30, decision_id="q", action="close_case"),
        event("phase_completed", 31),event("done", 32, phase=None),
    ])
    expect(log.locator(".trace-overview")).to_contain_text("Закрыто без изменения кода")
    expect(log.locator(".trace-group")).to_have_count(1)
    expect(log.locator(".trace-step")).to_have_count(2)
    expect(log.locator(".journal-timeline")).not_to_contain_text("Судья")
    expect(log.locator(".journal-timeline")).not_to_contain_text("Ждёт решения")
    log.get_by_role("button", name="Обсуждение").click()
    log.locator(".talk-call > summary").click()
    expect(log.locator(".talk-text").first).to_contain_text("Штатно.")
    expect(log.locator(".talk-text").first).not_to_contain_text('"verdict"')
    expect(log.locator(".journal-discussion")).to_contain_text("Закрыть без изменения кода")

def test_repeated_builds_keep_story_and_attempt_and_do_not_mix_pending_choices(graph_browser):
    page, *_ = graph_browser
    log = new_journal(page)
    rows = [event("started", 0, phase="build", story="S1")]
    for index in range(7):
        def step(kind, offset, **payload):
            return event(kind, index*10+offset, phase="build", story="S1" if index<6 else "S2", **payload)
        rows.extend([step("transition", 1), step("phase_started", 2),
                     step("command_started", 3, command="check"),
                     step("command_finished", 5, command="check", exit_code=int(index<5)),
                     step("phase_rejected" if index<5 else "phase_completed", 6)])
    rows.extend([dict(step("waiting",7),payload={"decision_id":"old","kind":"operation_failed","prompt":"Повтор?"}),
                 dict(step("waiting",8),payload={"decision_id":"new","kind":"manual_pause","prompt":"Продолжить?"}),
                 step("stopped",9)])
    page.evaluate("pushLog", rows)
    expect(log.locator(".trace-group")).to_have_count(7)
    expect(log.locator(".trace-group > summary").nth(5)).to_contain_text("S1 · Попытка 6")
    expect(log.locator(".trace-group > summary").last).not_to_contain_text("Попытка 7")
    expect(log.locator(".trace-step[data-kind=command_started]")).to_have_count(7)
    expect(log.locator(".trace-overview")).to_contain_text("Запуск остановлен")
    expect(log.locator(".trace-stream")).not_to_contain_text("Ждёт решения")
    page.get_by_label("Перейти к этапу запуска").select_option("5")
    expect(log.locator(".trace-group > summary").nth(5)).to_be_focused()

def test_factory_timeline_opens_intake_and_hands_off_to_decision_without_submitting(graph_browser, monkeypatch):
    from test_ocr_gate import launch, diagnosis, REJECT, PASS, finished, UID
    from test_ui_factory import open_board

    page, app, pid, _ = graph_browser
    _, rid, calls, reads = launch((app, pid), monkeypatch, [diagnosis(), REJECT, diagnosis("uncertain"), PASS])
    before = finished(app, rid)
    assert before["status"] == "waiting"
    open_board(page)
    page.locator(".desktop-tabs").get_by_role("button", name="Logs").click()
    log = page.locator(".factory-panel .journal-timeline")
    expect(log.locator(".trace-step.journal-call")).to_have_count(4)
    expect(log.locator(".trace-overview")).to_contain_text("Ждёт решения")
    expect(log).to_contain_text("На доработку")
    expect(log).to_contain_text("Уточнение диагноза")
    expect(log).not_to_contain_text("private-document")
    log.get_by_text("Исходная запись Intake").click()
    expect(log.locator(".trace-input")).to_contain_text(UID)
    page.get_by_role("button", name="Task Journal").click()
    journal=page.locator(".factory-panel .task-journal")
    expect(journal.get_by_label("Story журнала")).to_be_hidden()
    expect(journal.locator(".task-entry").first).to_be_visible()
    expect(journal).not_to_contain_text("private-document")
    page.get_by_role("button", name="Ход запуска").click()
    page.get_by_label("Источник журнала фабрики").select_option("intake")
    page.locator(".factory-log .log-receipt summary").first.click()
    expect(page.locator(".factory-log")).to_contain_text(UID)
    page.locator(".factory-log").get_by_text("Журнал запуска", exact=False).first.click()
    log.get_by_role("button", name="К решению").click()
    expect(page.locator(".mon-decisions")).to_contain_text("Продолжить разбор")
    assert app.engine.state(rid)["decision"]["decision_id"] == before["decision"]["decision_id"]
    assert len(calls) == 4 and len(reads) == 1

def test_factory_follow_up_is_linked_to_original_task(graph_browser, monkeypatch):
    from test_factory_route import proposal
    from test_ocr_gate import launch, diagnosis, PASS, finished, decide
    from test_ui_factory import open_board

    page, app, pid, _ = graph_browser
    finding = dict(key="write", title="Сбой записи", description="Не сохраняются изменения")
    vote = dict(id="f1", decision="create", reason="Подтверждено отдельно")
    replies = [diagnosis("no_defect"), PASS,
               dict(proposal("model_error", "no_defect"), follow_ups=[finding]),
               dict(PASS, route="model_error", follow_ups=[vote])]
    _, rid, *_ = launch((app, pid), monkeypatch, replies, downstream=("plan",))
    state = finished(app, rid)
    assert state["decision"]["kind"] == "factory_route"
    start_url = page.url
    open_board(page)
    logs = page.locator(".desktop-tabs").get_by_role("button", name="Logs")
    logs.click()
    page.locator(".journal-timeline").get_by_role("button", name="К решению").click()
    expect(page.locator(".mon-decisions")).to_contain_text("Выделить в задачу · Сбой записи · Подтверждено отдельно")
    assert decide(app, rid, state, "observe")["status"] == "done"
    parent, child = app.factory.board(pid)["tasks"]
    assert child["parent_task_id"] == parent["id"]
    page.goto(start_url)
    open_board(page)
    chip = page.locator(".flow-chip[data-status=created]")
    expect(chip).to_contain_text("из #" + str(parent["number"]))
    expect(chip).not_to_contain_text("Сервер")
    logs.click()
    expect(page.locator(".flow-related")).to_contain_text("Сопутствующий дефект #" + str(child["number"]))
    page.get_by_label("Источник журнала фабрики").select_option("intake")
    receipt = page.locator(".factory-log .log-receipt[data-status=follow_up]")
    receipt.locator("summary").click()
    expect(receipt).to_contain_text("Исходная задача #" + str(parent["number"]))
    expect(page.locator(".factory-log")).not_to_contain_text(parent["id"])
    page.locator(".factory-log").get_by_role("button", name="Сбой записи · Открыть задачу").click()
    expect(page.locator(".command-center .task-id")).to_have_count(1)
    assert page.evaluate("new URLSearchParams(location.hash.slice(1)).get('t')") == child["id"]


def test_factory_statistics_and_enrich_decision(graph_browser, monkeypatch):
    from test_factory_route import start
    from test_ui_factory import open_board
    page,app,pid,_=graph_browser
    app,rid,state=start((app,pid),monkeypatch)
    open_board(page)
    expect(page.locator(".factory-board [data-step=route]").first).to_contain_text("Выбор маршрута")
    page.locator(".desktop-tabs").get_by_role("button", name="Logs").click()
    page.get_by_label("Источник журнала фабрики").select_option("stats")
    stats=page.locator(".factory-stats")
    expect(stats.locator(".stats-metrics")).to_contain_text("Разборов")
    expect(stats).to_contain_text("rtk2")
    expect(stats).not_to_contain_text("private-document")
    expect(stats).not_to_contain_text("private-field")
    stats.locator("button.stats-line").first.click()
    timeline=page.locator(".factory-panel .journal-timeline")
    expect(timeline).to_contain_text("Проверка маршрута")
    timeline.get_by_role("button",name="К решению").click()
    decision=page.locator(".mon-decisions")
    expect(decision).to_contain_text("Нужно исследование")
    expect(decision).to_contain_text("Продолжить исследование")
    expect(decision).not_to_contain_text("Передать в разработку")
    expect(decision.locator("textarea[name=note]")).to_be_visible()
    assert app.engine.state(rid)["decision"]["revision"]==state["decision"]["revision"]
