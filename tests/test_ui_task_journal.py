"""Replay private task history against an isolated Composer server; no provider calls."""
from playwright.sync_api import expect

from test_ui_graph import graph_browser
from test_ui_journal import event, new_journal
from wf_composer.config import factory_preset
from wf_composer.engine_storage import dump, now, record
from wf_composer.story_journal import save_version


def test_task_journal_reads_current_story_and_versions_only_on_demand(graph_browser):
    page, app, pid, tid = graph_browser
    state = {"task": {"id": tid}, "stories": [{"id": sid, "title": sid+" задача"} for sid in ("S1","S2")],
             "artifacts": {}, "status": "done", "results": [], "queue": []}
    old = save_version(app.store, "Исходная версия <button>\n" + "Подробности\n"*1600 + "Конец файла")
    new = save_version(app.store, "Готовый результат")
    with app.store.transaction() as con:
        con.execute("""INSERT INTO runs(run_id,task_id,project_id,workspace,status,revision,
            config_json,state_json,created_at,updated_at) VALUES('test',?,?,?,'done',0,?,?,?,?)""",
            (tid,pid,"",dump(factory_preset("fast")),dump(state),now(),now()))
        for i, version in enumerate([old,new], 1):
            aid = "attempt"+str(i)
            state["queue"] = [dict(phase="build",story_id="S1")]
            state["results"].append(dict(phase="build",story_id="S1",attempt_id=aid,
                                         outcome="rejected" if i==1 else "accepted",result={}))
            record(con,"test",state,"phase_started",dict(attempt_id=aid))
            record(con,"test",state,"artifact",dict(name="implementation.md",version=version))
        record(con,"test",state,"story_note",dict(title="Повтор",text="Проверь старое решение",agent="executor"))
        record(con,"test",state,"story_access",dict(tool="story_read",name="implementation.md",agent="judge"))
        state["queue"] = [dict(phase="build",story_id="S2")]
        record(con,"test",state,"story_note",dict(title="Чужой результат",text="Другая Story",agent="judge"))

    page.evaluate("""async () => {
      const {sessionJournal}=await import("/static/session-journal.js");
      const {logRow}=await import("/static/monitor.js");
      const {token}=await fetch('/api/session').then(r=>r.json());
      const logs=document.createElement("section"),list=document.createElement("ol");
      logs.className="mon-live-log";
      logs.append(list);
      document.body.replaceChildren(logs);
      window.requests=[];
      const api=async (path,body)=>{
        window.requests.push(body);
        const res=await fetch("/api"+path,{method:"POST",headers:{"Content-Type":"application/json","X-WF-Token":token},
          body:JSON.stringify(body)});
        const data=await res.json();
        if(!res.ok) throw new Error(data.error);
        return data;
      };
      const journal=sessionJournal(logs,list,{api,live:()=>true},"/runs/test",logRow);
      journal.append([{kind:"started",phase:"build",payload:{}}]);
    }""")
    expect(page.locator(".journal-timeline")).to_be_visible()
    assert page.evaluate("requests") == []
    page.get_by_role("button", name="Task Journal").click()
    entries = page.locator(".task-entry")
    expect(entries).to_have_count(7)
    assert [r["action"] for r in page.evaluate("requests")] == ["list"]
    page.get_by_label("Story журнала").select_option("S1")
    expect(entries).to_have_count(6)
    expect(page.locator(".task-journal")).not_to_contain_text("Чужой результат")
    expect(entries.filter(has_text="На доработку")).to_have_count(1)
    expect(entries.filter(has_text="Принято")).to_have_count(1)
    page.get_by_label("Раздел журнала").select_option("artifacts")
    expect(entries).to_have_count(2)
    old_entry = entries.filter(has_text="v1")
    old_entry.locator("summary").click()
    expect(old_entry).to_contain_text("Исходная версия <button>")
    expect(old_entry.locator("button:not(.trace-links button)")).to_have_count(0)
    expect(old_entry).not_to_contain_text("Конец файла")
    old_entry.get_by_role("button", name="Читать дальше").click()
    expect(old_entry).to_contain_text("Конец файла")
    request = page.evaluate("requests.at(-1)")
    assert request["action"]=="read" and request["offset"]==16000 and request["story_id"]=="S1"
    old_entry.get_by_role("button", name="Записи попытки").click()
    expect(entries.filter(has_text="На доработку")).to_have_count(1)
    expect(page.get_by_label("Попытка",exact=True)).to_have_value("attempt1")
    page.get_by_role("button", name="Сбросить",exact=True).click()
    expect(entries).to_have_count(6)
    page.get_by_label("Поиск по журналу").fill("старое решение")
    page.get_by_role("button",name="Найти").click()
    expect(entries).to_have_count(1)
    entries.locator("summary").click()
    expect(entries.locator(".talk-text")).to_contain_text("Проверь старое решение")
    page.get_by_role("button", name="Сбросить",exact=True).click()
    page.get_by_label("Раздел журнала").select_option("access")
    expect(entries).to_have_count(1)
    expect(entries).to_contain_text("Судья")
    page.set_viewport_size({"width":370,"height":780})
    assert page.locator(".mon-live-log").evaluate("n=>n.scrollWidth<=n.clientWidth+1")


def test_session_grouping_and_compaction_are_visible_without_opening_prompts(graph_browser):
    page, *_ = graph_browser
    log = new_journal(page)
    meta = dict(stage="build", agent="executor", runtime="pi",session="s1",status="running")
    data = dict(reason="overflow", status="completed", turns=[1,2], will_retry=True,
                tokens_before=8000,tokens_after=3000,usage=dict(input_tokens=42,cached_input_tokens=20,output_tokens=11))
    page.evaluate("pushLog", [
        event("started", 0, phase="build"),
        event("call_started",1,phase="build",call_id="a",call=meta),
        event("agent_message",2,phase="build",call_id="a",compaction=data,text="Pi · Сжатие контекста"),
        event("call_completed",3,phase="build",call_id="a",call=dict(meta,status="ok")),
        event("call_started",4,phase="build",call_id="b",call=dict(meta,resumed=True,stage="classification")),
    ])
    log.get_by_label("Тип шага").select_option("compaction")
    expect(log.locator(".trace-step")).to_have_count(1)
    expect(log.locator(".trace-step")).to_contain_text("8 000 → 3 000")
    log.get_by_role("button", name="Sessions",exact=True).click()
    expect(log.locator(".session-cards .trace-group")).to_have_count(1)
    expect(log.locator(".session-call")).to_have_count(2)
    expect(log.locator(".session-cards")).to_contain_text("Запрос будет повторён")
    assert page.evaluate("requests") == []
    log.get_by_role("button",name="№1 · Реализация").click()
    expect(log.locator(".journal-inspect .journal-modes")).to_be_visible()
    assert page.evaluate("requests")==["/runs/test/context"]
    log.get_by_role("button",name="← Sessions").click()
    expect(log.locator(".session-cards")).to_be_visible()


def test_demo_sessions_and_task_journal_permissions(graph_browser):
    page, *_ = graph_browser
    data = page.evaluate("""async config=>{
      const {demoContext}=await import("/static/demo-context.js");
      const {planTransition}=await import("/static/transition-plan.js");
      const record={task:{id:"t",prompt:"Task"},hierarchy:{accepted:[]}};
      config.phases.test_first.enabled=true;
      config.phases.test_first.settings.cfg=true;
      const preview=(source,scenario)=>{
        const plan=planTransition(config,source,{scenario},[]);
        const result=demoContext(record,[],{...plan,source,config,pending:[]});
        return {resumed:result.resumed,tools:result.tools};
      };
      const result=[preview("test_first","tests"),preview("build","incoming"),preview("build","classification")];
      config.phases.build.model_options={executor:{session:"continue",disabled_tools:["read_artifact"]}};
      result.push(preview("build","incoming"),preview("verify","command"));
      return result;
    }""", factory_preset("fast"))
    assert [item["resumed"] for item in data]==[True,False,True,True,False]
    journal={"story_overview","story_search","story_read","story_note"}
    assert journal <= set(data[1]["tools"])
    assert journal.intersection(data[3]["tools"])=={"story_note"}
    assert not journal.intersection(data[4]["tools"])
