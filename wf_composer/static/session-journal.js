import {modelLabel} from "./text-format.js";
import {isActivity} from "./journal-history.js";
import {qualityStages,compactionInfo} from "./journal-text.js";
import {sessionCards} from "./session-cards.js";
import {taskJournal} from "./task-journal.js";
import {timelineView} from "./journal-timeline.js";
import {discussionView} from "./journal-discussion.js";
import {phaseNames,roleNames,environmentTitle} from "./transition-plan.js";
import {estimate, requestUsage, renderUsage, documentDelivery} from "./context-usage.js";
import {requestBlocks, systemSections} from "./transition-context.js";

const stages = {revision:"Доработка артефакта",ocr_agent:"Диагностика",ocr_gate:"Проверка диагноза",route:"Выбор маршрута",route_gate:"Проверка маршрута",route_research:"Доисследование",briefing:"Брифинг",panel_product_owner:"Брифинг · Product Owner",panel_engineer:"Брифинг · Engineer",
  panel_tester:"Брифинг · Tester",synthesis:"Сводка брифинга",knowledge:"Отбор правил",research:"Исследование кода",decomposition:"Разбиение на Epic и Story",
  independent:"Независимый разбор",cause_analysis:"Анализ первопричины",
  build_route_gate:"Проверка маршрута Build",
  architect:"Проектирование",plan:"План реализации",cfg:"Карта ветвлений",tests:"Написание тестов",build:"Реализация",
  test_recovery:"Восстановление тестов",build_recovery:"Продолжение Build",environment_setup:environmentTitle,environment_recovery:"Восстановление окружения",
  scope_check:"Перепроверка замечания",scope_hierarchy:"Проверка объёма Story",scope_graph:"Проверка карты ветвлений",
  update_map:"Обновление карты ветвлений",
  classification:"Классификация изменений",command:"Подбор команды",verify_scope:"Охват проверок",incident_replay:"Воспроизведение инцидента",verify_analysis:"Анализ результатов",review_analysis:"Анализ заключений",gate:"Проверка результата",review:"Ревью",complete:"Сообщение коммита"};
const label = key=>stages[key] || phaseNames[key] || key;
const runtime = call=>call.runtime === "pi" ? "Pi SDK" : "Codex CLI";
const number = n=>new Intl.NumberFormat("ru-RU").format(n);
function node(tag,text,cls) {
  const item=document.createElement(tag);
  if(text!=null) item.textContent=text;
  if(cls) item.className=cls;
  return item;
}
function button(title,fn) {
  const b=node("button",title);
  b.type="button"; b.onclick=fn;
  return b;
}
export function runLabel(run,number) {
  const state={running:"В работе",waiting:"Ждёт решения",done:"Завершён",failed:"Ошибка",stopped:"Остановлен"};
  const date=new Date(run.created_at).toLocaleString("ru-RU",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"});
  return ["Запуск "+number,date,state[run.status] || run.status].join(" · ");
}
function select(title) {
  const s=node("select");
  s.setAttribute("aria-label",title);
  return s;
}
const diagnosticsLabels={
  websocket:"Соединение WebSocket прервано", network:"Сбой сети", timeout:"Истекло время ожидания",
  process:"Процесс Pi SDK прерван", auth:"Ошибка доступа", rate_limit:"Лимит провайдера",
  unavailable:"Провайдер временно недоступен", invalid:"Запрос отклонён", cancelled:"Запрос отменён",
  parameters:"Параметры модели недоступны", iterations:"Лимит обращений", context:"Контекстное окно модели заполнено", length:"Модель прервала ответ из-за ограничения длины",
  empty:"Пустой ответ", incomplete:"Незавершённый ответ", session:"Ошибка сессии", model:"Модель недоступна",
};
function diagnostics(request,call,choose) {
  const panel=node("div",null,"journal-diagnostics");
  for(const entry of request.pi?.compactions || []) {
    const info=compactionInfo(entry);
    const row=node("section");
    row.dataset.status=info.tone==="error" ? "failed" : "ok";
    row.append(node("strong",info.title+" · "+info.badge),node("p",info.text));
    for(const turn of entry.turns || []) if(turn>0 && turn<=request.pi.turns?.length)
      row.append(button("Запрос №"+turn,()=>choose(turn-1)));
    panel.append(row);
  }
  for(const d of request.pi?.diagnostics || []) {
    const row=node("section");
    const recovered=call.status==="ok";
    row.dataset.status=recovered ? "ok" : "failed";
    row.append(node("strong",d.deadline==="idle" ? "Нет активности Pi" :
      d.deadline==="total" ? "Истёк общий тайм-аут Pi" : diagnosticsLabels[d.kind] || "Ошибка Pi SDK"));
    if(d.turn) row.append(button("Запрос №"+d.turn,()=>choose(d.turn-1)));
    const phase=d.phase==="after_message_stream_start" ? "После начала ответа" :
      d.phase==="before_message_stream_start" ? "До начала ответа" : "";
    const retry=d.retryDelayMs && "Повтор через "+d.retryDelayMs/1000+" с"+(d.retryTransport==="sse" ? " · SSE" : "");
    row.append(node("p",[phase,retry,recovered && "Вызов завершён успешно",
      d.recovered && "Восстановлено из локальной сессии Pi"].filter(Boolean).join(" · ")));
    const details=node("details");
    const facts=[["Провайдер и модель",modelLabel(call.model)],["Транспорт",d.transport],
      ["Тип",d.type],["Код",d.code || (d.kind==="websocket" ? "WebSocket error" : d.kind)],["HTTP",d.http],["Завершение",d.stopReason],["Стадия",d.phase],
      ["Размер запроса, байт",d.requestBytes],["Длительность, мс",d.durationMs],["Код процесса",d.exitCode]];
    details.append(node("summary","Техническая диагностика"));
    for(const [key,value] of facts) if(value!=null) details.append(node("div",key+" · "+value));
    row.append(details);
    panel.append(row);
  }
  panel.hidden=!panel.childElementCount;
  return panel;
}
function inspect(box, request, call) {
  const prompt=request.parts.map(p=>p.before+p.text).join("");
  const turns=request.pi?.turns?.length || 1;
  const header=node("div",null,"journal-modes"), body=node("div",null,"journal-body");
  const picker=select("Обращение Pi");
  for(let i=0;i<turns;i++) picker.add(new Option("Запрос "+(i+1)+" из "+turns,i));
  picker.hidden=turns===1;
  const tabs=new Map();
  let view="Состав", text="";
  for(const name of ["Состав","Текст запроса","Ответ"]) {
    const b=button(name,()=>{view=name;render();});
    tabs.set(name,b); header.append(b);
  }
  const copy=button("Копировать",async()=>{
    try {await navigator.clipboard.writeText(text);copy.textContent="Скопировано";}
    catch {copy.textContent="Нет доступа";}
  });
  header.append(picker,copy);
  const budget=node("div");
  const issues=diagnostics(request,call,index=>{
    picker.selectedIndex=Math.min(index,turns-1);
    view="Текст запроса";
    render();
  });
  box.replaceChildren(issues,header,budget,body);
  function render() {
    const blocks=requestBlocks({...request,prompt},Number(picker.value));
    const reply=view==="Ответ";
    if(reply) budget.hidden=true;
    else requestUsage(budget,request,blocks,Number(picker.value));
    text=reply ? [request.browser_action ? "Действие браузера. Подробности доступны на вкладке Browser." : request.response,request.error].filter(Boolean).join("\n\n") :
      blocks.map(b=>"["+b.role.toUpperCase()+"]\n"+b.text).join("\n\n");
    copy.disabled=!text; copy.textContent="Копировать"; picker.hidden=reply || turns===1;
    for(const [name,b] of tabs) b.setAttribute("aria-pressed",String(name===view));
    body.replaceChildren();
    if(reply) {
      body.append(node("pre",text || (call.status==="running" ? "Ожидаем ответ…" : "Полный ответ не сохранялся. Проверьте события вызова.")));
      return;
    }
    if(!request.pi?.turns) body.append(node("p",request.cli?.blocks?.length
      ? "Инструкции взяты из журнала Codex CLI. Полный сетевой запрос недоступен."
      : "Сохранено сообщение Workflow Composer. Внутренние инструкции среды недоступны.","mon-muted"));
    if(view==="Текст запроса") {body.append(node("pre",text)); return;}
    for (const line of documentDelivery(request)) body.append(node("p",line,"mon-muted"));
    function part(title,value,layer=true) {
      const row=node("details");
      const summary=node("summary",title);
      if(layer) summary.append(node("small","≈ "+number(estimate(value))+" ток."));
      row.append(summary,node("pre",value)); body.append(row);
    }
    const settings={...request.parameters};
    const level=request.pi?.thinking || request.cli?.effort;
    if(level) settings.thinking=level;
    if(request.tools) settings.tools=request.tools;
    if(Object.keys(settings).length) part("Настройки вызова",JSON.stringify(settings,null,2),false);
    const own=blocks.findLastIndex(b=>b.role==="user" && b.text===prompt);
    blocks.forEach((b,index)=>{
      const role=b.role.toUpperCase();
      if(index===own) for(const p of request.parts) part(role+" · "+p.label,p.before+p.text);
      else if(request.pi && ["system","developer"].includes(b.role)) {
        for(const section of systemSections(b.text)) part(role+" · "+section.label,section.text);
      } else part(role,b.text);
    });
    if(request.excluded?.length) body.append(node("p","Вне запроса · "+request.excluded.join(", "),"mon-muted"));
  }
  picker.onchange=render;
  render();
}

// Preserve expanded messages, text selection and in-flight requests across polling cycles.
export function sessionJournal(logs,list,ctx,path,logRow) {
  const filters=node("div",null,"journal-filters");
  const phase=select("Фаза журнала"), stage=select("Этап журнала"), session=select("Сессия агента");
  const reset=button("Сбросить",()=>{
    phase.value=stage.value=session.value=timeline.focus.value="";
    filter();logs.scrollTop=0;
  });
  const totals=node("small"), empty=node("p",null,"mon-muted");
  // Keep the entire run searchable, but only attach one page of event rows.
  const pageSize=150;
  let visible=[],page=null;
  const pages=node("div",null,"journal-pages"), range=node("span");
  const previous=button("←",()=>turn(-1)), next=button("→",()=>turn(1));
  previous.setAttribute("aria-label","Предыдущие события");
  next.setAttribute("aria-label","Следующие события");
  pages.append(previous,range,next);
  function turn(delta) {
    page=Math.floor(Number(range.dataset.start)/pageSize)+delta;
    renderPage();
    logs.scrollTop=0;
  }
  function renderPage() {
    const last=Math.max(0,Math.ceil(visible.length/pageSize)-1);
    const index=Math.max(0,Math.min(last,page ?? last));
    const start=index*pageSize;
    pages.hidden=last===0 || list.hidden;
    range.dataset.start=start;
    range.textContent=(start+1)+"–"+Math.min(start+pageSize,visible.length);
    previous.disabled=!index;
    next.disabled=index===last;
    const rows=list.hidden ? [] : visible.slice(start,start+pageSize).map(entry=>
      entry.node ??= logRow(entry.event,entry.call));
    if(list.childElementCount!==rows.length || rows.some((row,i)=>list.children[i]!==row))
      list.replaceChildren(...rows);
  }
  const activeReply=()=>!discussion.box.hidden && discussion.box.querySelector("details[data-status=running]");
  const down=button("К последним ↓",()=>{
    const active=activeReply();
    if(active) {
      logs.scrollTop+=active.getBoundingClientRect().top-filters.getBoundingClientRect().bottom-8;
      active.querySelector("summary").focus({preventScroll:true});
    } else { page=null;renderPage();logs.scrollTop=logs.scrollHeight; }
  });
  const foot=node("div",null,"journal-stats"); foot.append(totals,pages,down);
  const tabs=node("div",null,"log-views");
  const calls=new Map(),sessions=new Map(),entries=[];
  let mode=new URLSearchParams(location.hash.slice(1)).get("log");
  let origin,previousMode;
  const back=button("",()=>{
    const target=origin;
    setMode(previousMode);
    if(previousMode==="timeline") timeline.showCall(target);
  });
  const modes={journal:"Task Journal",sessions:"Sessions",events:"Events",timeline:"Ход запуска",discussion:"Обсуждение"};
  for(const [key,title] of Object.entries(modes)) {
    const item=button(title,()=>setMode(key));
    item.dataset.mode=key;
    tabs.append(item);
  }
  back.hidden=true;
  tabs.append(back);
  function chooseSession(id) {
    phase.value=stage.value="";session.value=id || "";
    filter();
    logs.scrollTop=0;
  }
  const timeline=timelineView({logs,filters,label,sessions,chooseSession,jump,decision:ctx.toDecision,openTask:ctx.openTask,
    source:ctx.logSource,live:ctx.live,readFile:async file=>{
      const result=await ctx.api(path+(file.name==="summary_report.md"?"/report":"/artifact?path="+encodeURIComponent(file.path)));
      return result.content ?? result.text ?? result.report ?? result;
    }});
  timeline.focus.addEventListener("change",()=>{reset.disabled=!(phase.value || stage.value || session.value || timeline.focus.value);});
  const discussion=discussionView(ctx,path,label,jump);
  const cards=sessionCards({sessions,label,jump});
  const journal=taskJournal({api:ctx.api,path,live:ctx.live,label,calls,jump,selectStory:id=>{
    if(ctx.selectStory) ctx.selectStory(id);
    else {
      story=id;
      ctx.updateUrl?.("story",id);
      filter();
    }
  }});
  const picker=select("Запуск задачи");
  if(ctx.runs?.length>1) {
    ctx.runs.forEach((r,i)=>picker.add(new Option(runLabel(r,ctx.runs.length-i),r.run_id)));
    picker.value=ctx.run.run_id;
    picker.onchange=()=>ctx.selectRun(picker.value,"log").catch(e=>{picker.value=ctx.run.run_id;ctx.notice(e.message);});
    tabs.append(picker);
  }
  function updateStatus(status) {
    if(!picker.options.length) return;
    const run=ctx.runs[picker.selectedIndex];
    if(run && status!==run.status) {
      run.status=status;
      picker.selectedOptions[0].textContent=runLabel(run,ctx.runs.length-picker.selectedIndex);
    }
  }
  function jump(call) {
    previousMode=logs.dataset.logView;
    if(previousMode==="journal") {
      phase.value=stage.value=session.value="";
      if(story && story!==call.event.story_id) {
        if(ctx.selectStory) ctx.selectStory("");
        else story="";
      }
    }
    setMode("events");
    if(["timeline","sessions","journal"].includes(previousMode)) {
      origin=call;
      back.textContent=previousMode==="timeline" ? "← К шагу №"+call.index : "← "+modes[previousMode];
      back.hidden=false;
    }
    const index=visible.findIndex(item=>item.event===call.event);
    if(index<0) return;
    page=Math.floor(index/pageSize);renderPage();
    const row=visible[index].node;
    if(!row) return;
    row.querySelector("details").open=true;
    row.querySelector("summary").focus({preventScroll:true});
    logs.scrollTop+=row.getBoundingClientRect().top-filters.getBoundingClientRect().bottom;
  }
  function showMode(key) {
    logs.dataset.logView=key;
    discussion.box.hidden=key!=="discussion";
    list.hidden=key!=="events";
    timeline.box.hidden=key!=="timeline";
    if(timeline.box.hidden) timeline.box.remove();
    else if(!timeline.box.parentNode) empty.before(timeline.box);
    cards.box.hidden=key!=="sessions";
    journal.box.hidden=key!=="journal";
    for(const control of [phase,stage,session,reset]) control.hidden=!journal.box.hidden;
    foot.hidden=!["events","discussion"].includes(key);
    for(const tab of tabs.querySelectorAll("[data-mode]"))
      tab.setAttribute("aria-pressed",String(tab.dataset.mode===key));
  }
  function setMode(key) {
    mode=key;
    ctx.updateUrl?.("log",key==="timeline"?"":key);
    showMode(key);
    filter();
    logs.scrollTop=0;
  }
  filters.append(tabs,phase,stage,session,reset,foot);
  const budget=node("div");
  logs.prepend(filters,budget);logs.append(timeline.box,discussion.box,cards.box,journal.box,empty);
  let story="";
  function collect(event) {
    const id=event.payload?.call_id;
    if(event.kind==="call_started" && id) {
      const call={...event.call,event,index:calls.size+1,phase:event.phase,agent:event.call?.agent || event.payload.reviewer || "executor",
        model:event.call?.model || event.payload.model,stage:event.call?.stage || event.phase};
      calls.set(id,call);
      const li=node("li",null,"journal-call"), info=node("details"), summary=node("summary");
      const data=node("div",null,"journal-inspect");
      const badge=button("",()=>chooseSession(call.session));
      const caption=node("div",null,"journal-caption");
      const title=node("strong",[phaseNames[event.phase] || event.phase,label(call.stage),roleNames[call.agent] || call.agent].join(" · "));
      const model=node("span");
      const time=node("time",new Date(event.created_at).toLocaleTimeString("ru-RU"));
      time.title=new Date(event.created_at).toLocaleString("ru-RU");
      caption.append(node("small","№"+call.index),time,title,badge);
      summary.append(node("span","Запрос и ответ"),model);
      info.append(summary,data);
      li.append(caption,info);
      let version=0,loaded=false;
      async function load() {
        const revision=++version;
        data.replaceChildren(node("p","Загрузка…"));
        try {
          const result=await ctx.api(path+"/context",{phase:event.phase,call_id:id,incoming:true});
          if(version!==revision || !ctx.live()) return;
          if(result.request) inspect(data,result.request,call);
          else data.replaceChildren(node("p","Для этого вызова контекст не сохранялся."));
          loaded=true;
        } catch(e) {if(version===revision) data.replaceChildren(node("p",e.message),button("Повторить",load));}
      }
      info.ontoggle=()=>{if(info.open && !loaded) load();};
      const stateName={running:"В работе",interrupted:"Прерван",failed:"Ошибка"};
      call.refresh=()=>{
        li.dataset.status=call.status || "running";
        const sid=call.session;
        if(sid && !sessions.has(sid)) sessions.set(sid,sessions.size+1);
        badge.hidden=!sid;
        badge.textContent="Сессия "+sessions.get(sid)+(call.resumed?" · продолжение":" · новая");
        badge.title="Показать все вызовы сессии";
        model.textContent=[event.story_id,runtime(call),modelLabel(call.model),stateName[call.status]].filter(Boolean).join(" · ");
      };
      call.finish=()=>{
        call.refresh();loaded=false;version++;
        if(info.open) load();
      };
      call.refresh();
      return li;
    }
    if(event.kind==="call_completed" && calls.has(id)) {
      const call=calls.get(id);
      Object.assign(call,event.call);
      call.latest=event.payload.context_usage ?? call.latest;
      call.finish();
      const elapsed=Date.parse(call.finished_at)-Date.parse(call.started_at);
      const row=node("li",null,"journal-finish");
      row.dataset.status=call.status;
      const verdict = event.payload.verdict;
      const result = verdict==="reject" ? "Вердикт · отклонено" : verdict==="pass" ? "Вердикт · пройдено" :
        call.status==="failed" ? "Ошибка" : call.status==="interrupted" ? "Прерван" : "Завершён";
      row.append(node("strong","№"+call.index+" · "+result),
        node("span",[Number.isFinite(elapsed) && (elapsed/1000).toLocaleString("ru-RU")+" с",
          call.turns && "Запросов "+call.turns, call.peak && "Пик входа "+number(call.peak),
          call.input_tokens!=null && "Вход "+number(call.input_tokens),call.output_tokens!=null && "Выход "+number(call.output_tokens),
          call.cached_input_tokens>0 && "Кэш "+number(call.cached_input_tokens)].filter(Boolean).join(" · ")));
      return row;
    }
    const call=calls.get(id);
    if(call && event.payload?.compaction) (call.compactions??=[]).push(event.payload.compaction);
    if(call && event.kind==="agent_message" && typeof event.payload.text==="string" &&
       !isActivity(event.payload)) {
      call.excerpt=event.payload.text;
    }
    return null;
  }
  function options(input,title,values) {
    const old=input.value;
    const signature=JSON.stringify([...values]);
    if(input.dataset.values===signature) return;
    input.dataset.values=signature;
    input.replaceChildren(new Option(title,""),...[...values].map(([key,name])=>new Option(name,key)));
    if(values.has(old)) input.value=old;
  }
  function showLatest(call) {
    if(!call) {budget.hidden=true;return;}
    const related=call.session ? [...calls.values()].filter(c=>c.session===call.session) : [call];
    const totals=related.map(c=>(c.status==="running" || c.input_tokens==null) && c.latest?.total || c);
    const summary={session_known:!!call.session,partial:related.some(c=>c.status!=="ok")};
    for(const key of ["input_tokens","output_tokens","cached_input_tokens"]) {
      const counts=totals.map(c=>c[key]).filter(Number.isSafeInteger);
      if(counts.length && (key!=="cached_input_tokens" || counts.length===totals.length))
        summary[key]=counts.reduce((sum,n)=>sum+n,0);
      if(key!=="cached_input_tokens" && counts.length!==totals.length) summary.partial=true;
    }
    const name=call.session ? "Сессия "+sessions.get(call.session) : "Вызов №"+call.index;
    renderUsage(budget,{usage:call.latest,limit:call.latest?.context_window,
      session:summary,title:name+" · последний запрос"});
  }
  function filter(keepPage=false,incoming) {
    if(keepPage!==true) {page=null;back.hidden=true;}
    journal.sync(story,incoming);
    if(!journal.box.hidden) {
      budget.hidden=empty.hidden=true;
      return;
    }
    const inStory=entries.filter(item=>!story || item.event.story_id===story);
    const phases=new Map(),stages=new Map(),available=new Map();
    for(const {event} of inStory) if(event.phase) phases.set(event.phase,phaseNames[event.phase] || event.phase);
    options(phase,"Все фазы",phases);
    for(const {event,step} of inStory) if(step && (!phase.value || event.phase===phase.value)) stages.set(step,label(step));
    options(stage,"Все этапы",stages);
    for(const {event,call} of inStory) {
      if(!call?.session || (phase.value && event.phase!==phase.value) || (stage.value && call.stage!==stage.value)) continue;
      available.set(call.session,"Сессия "+sessions.get(call.session)+" · "+(roleNames[call.agent] || call.agent)+" · "+runtime(call));
    }
    options(session,"Все сессии",available);
    let count=0,latest;
    visible=inStory.filter(({event,call,step})=>!(phase.value && event.phase!==phase.value ||
      stage.value && step!==stage.value || session.value && call?.session!==session.value));
    const shown=visible.length;
    for(const entry of visible) if(entry.event.kind==="call_started") {count++;latest=entry.call;}
    renderPage();
    if(!list.hidden) showLatest(latest);
    else {
      budget.hidden=true;
      if(!cards.box.hidden) cards.render(visible);
      else if(!discussion.box.hidden) discussion.render(visible);
      else timeline.render(visible,!!(phase.value || stage.value || session.value || story));
    }
    totals.textContent="События · "+shown+"    Вызовы · "+count+"    Сессии · "+(session.value?1:available.size);
    empty.hidden=shown>0 || list.hidden; empty.textContent=entries.length?"Нет событий для этого выбора.":"Журнал пуст.";
    reset.disabled=!(phase.value || stage.value || session.value || !timeline.box.hidden && timeline.focus.value);
    down.textContent=activeReply() ? "К активному ↓" : "К последним ↓";
    down.hidden=shown===0;
  }
  filters.addEventListener("change",()=>{logs.scrollTop=0;});
  phase.onchange=()=>{stage.value=session.value="";filter();};
  stage.onchange=()=>{session.value="";filter();};
  session.onchange=filter;
  let eventTarget=new URLSearchParams(location.hash.slice(1)).get("event");
  function append(incoming,storyId) {
    const keepPage=story===storyId;
    story=storyId ?? new URLSearchParams(location.hash.slice(1)).get("story") ?? "";
    for(const event of incoming || []) {
      if(event.kind==="context_usage") {
        const call=calls.get(event.payload.call_id);
        if(call) {
          call.latest=event.payload;
          call.peak=Math.max(call.peak || 0,event.payload.input_tokens||0);
          call.turns=(call.turns||0)+1;
        }
        continue;
      }
      const item=collect(event);
      const entry={event,node:item,call:calls.get(event.payload?.call_id)};
      const file=event.kind==="artifact" && event.payload?.name;
      const setup=event.kind==="environment_setup" || event.payload?.details?.stage==="environment_setup" ||
        file==="environment.json" || file && file.startsWith("environment-") && file.endsWith(".log");
      entry.step=qualityStages[event.kind] || entry.call?.stage ||
        (setup ? "environment_setup" : event.kind==="environment_recovery" ? event.kind : null);
      entries.push(entry);
      timeline.history.add(entry);
    }
    // Older streams can contain just loose terminal output without any run lifecycle.
    showMode(Object.hasOwn(modes,mode)?mode:timeline.history.active?"timeline":"events");
    filter(keepPage,incoming);
    if(eventTarget) {
      const index=visible.findIndex(entry=>String(entry.event.id)===eventTarget);
      if(index<0) return;
      eventTarget=null;
      setMode("events");
      page=Math.floor(index/pageSize);renderPage();
      const row=visible[index]?.node;
      if(row) {
        const detail=row.querySelector("details");
        if(detail) detail.open=true;
        row.tabIndex=-1;
        requestAnimationFrame(()=>{row.focus({preventScroll:true});row.scrollIntoView({block:"center"});});
      }
    }
  }
  showMode(Object.hasOwn(modes,mode)?mode:"timeline");
  return {append,updateStatus};
}
