import {factoryStats} from "./factory-stats.js";
import {mountJournal} from "./factory-journal.js";
import {desktopTabs,factoryMapToggle} from "./desktop.js";
import {icon} from "./shell.js";
import {runReports} from "./run-reports.js";
import {sessionJournal,runLabel} from "./session-journal.js";
import {logRow} from "./monitor.js";

const labels={inbox:"Принято",failed:"Ошибка",done:"Завершено",error:"Ошибка",running:"В работе",
  interrupted:"Прервано",waiting:"Ждёт решения",stopped:"Остановлено",queued:"В очереди",created:"Создано"};
const enc=encodeURIComponent;

// Persist the board editor while browsing runs. Only fetch events for the open journal.
export function factoryPanels(root,{el,btn,api,go,pid,demo,editor}) {
  const params=new URLSearchParams(location.hash.slice(1));
  let section=["log","reports","journal"].includes(params.get("section"))?params.get("section"):"graph";
  let selected=params.get("source"), runId=params.get("r"), tasks=[], stopped=false;
  let generation=0, timer, optionsKey="", loadedKey="", reload;
  const tabs=desktopTabs({el,btn,graph:()=>show("graph"),ledger:()=>show("journal"),journal:()=>show("log"),reports:()=>show("reports")},section);
  const actions=el("div",null,"phase-actions"), tools=el("div",null,"flow-tools");
  const presets=btn("Шаблоны",()=>editor().togglePresets());
  presets.prepend(icon("layers"));
  presets.setAttribute("aria-expanded","false");
  actions.append(tools,factoryMapToggle(root,btn,"board:"+pid),presets);
  tabs.append(actions);
  const library=el("div",null,"command-library"), map=el("div",null,"factory-map");
  const panel=el("section",null,"factory-panel"), filters=el("div",null,"flow-filters");
  const task=el("select"), runs=el("select"), content=el("div"), message=el("p",null,"flow-message");
  const completion=el("div");
  let statsOffset=0;
  const open=btn("Открыть задачу",()=>go(pid,"graph",selected,runId || "",{section}));
  task.setAttribute("aria-label","Источник журнала фабрики");
  runs.setAttribute("aria-label","Запуск задачи");
  message.setAttribute("role","status");
  filters.append(task,runs,open);
  const related=el("div",null,"flow-filters flow-related");
  panel.append(filters,related,message,content);
  const ledger=el("section",null,"fj");
  let journal;
  root.append(tabs,library,map,panel,ledger);
  function reflect() {
    root.dataset.section=section;
    actions.hidden=library.hidden=map.hidden=section!=="graph";
    panel.hidden=section==="graph" || section==="journal";
    ledger.hidden=section!=="journal";
    if(!ledger.hidden) journal ??=mountJournal(ledger,{el,btn,api,go,pid,demo});
    for(const tab of tabs.querySelectorAll("[data-view]")) {
      if(tab.dataset.view===section) tab.setAttribute("aria-current","page");
      else tab.removeAttribute("aria-current");
    }
  }
  reflect();
  function address(key,value) {
    const query=new URLSearchParams(location.hash.slice(1));
    if(key) {
      if(value) query.set(key,value); else query.delete(key);
    }
    for(const [key,value] of Object.entries({section,source:selected,r:runId})) {
      if(value) query.set(key,value); else query.delete(key);
    }
    history.replaceState(history.state,"","#"+query);
  }
  function show(next) {
    if(section===next) return;
    if(presets.getAttribute("aria-expanded")==="true") editor().togglePresets();
    section=next;
    reflect();
    optionsKey="";
    update(tasks);
    if(section==="graph") window.dispatchEvent(new Event("resize"));
    address();
  }
  task.onchange=()=>{selected=task.value;runId=null;address("story","");load();};
  runs.onchange=()=>{runId=runs.value;address("story","");load();};
  function taskLink(id,label) {
    const t=tasks.find(item=>item.id===id);
    const link=btn(label+(t?" #"+t.number:""),()=>go(pid,"graph",id));
    if(t) link.title=t.title.split("\n")[0];
    return link;
  }
  function showRelated() {
    const t=tasks.find(item=>item.id===selected);
    const children=new Map();
    if(t && t.run_id===runId) {
      for(const item of t.follow_ups || []) if(item.task_id) children.set(item.task_id,item.title);
    }
    const key=JSON.stringify([t?.parent_task_id,...children]);
    if(related.dataset.links===key) return;
    related.dataset.links=key;
    related.replaceChildren();
    if(t?.parent_task_id) related.append(taskLink(t.parent_task_id,"Исходная задача"));
    for(const [id,title] of children) {
      const link=taskLink(id,"Сопутствующий дефект");
      if(!link.title && title) {
        link.title=title;
        link.append(" · "+title);
      }
      related.append(link);
    }
  }
  function update(items) {
    tasks=items;
    if(section==="graph" || section==="journal") {
      loadedKey="";
      clearTimeout(timer);
      generation++;
      return;
    }
    showRelated();
    const available=tasks.filter(t=>t.run_id).reverse();
    const key=JSON.stringify([section,...available.map(t=>[t.id,t.run_id,t.title])]);
    if(key===optionsKey) {
      if(["intake","stats"].includes(selected)) reload?.();
      else if(!runs.hidden) {
        const current=available.find(t=>t.id===selected);
        if(current && current.run_id===runId && runs.selectedOptions[0]) {
          const option=runs.selectedOptions[0];
          const title=runLabel({created_at:option.dataset.created,status:current.status},runs.options.length-runs.selectedIndex);
          if(option.text!==title) option.text=title;
        }
      }
      return;
    }
    optionsKey=key;
    const journal=section==="log";
    task.setAttribute("aria-label",journal?"Источник журнала фабрики":"Задача фабрики");
    task.replaceChildren();
    if(journal) {
      task.add(new Option("Intake · Приём и проверки","intake"));
      task.add(new Option("Статистика Enrich","stats"));
    }
    for(const t of available) task.add(new Option("#"+t.number+" · "+t.title.split("\n")[0],t.id));
    if(!(journal && ["intake","stats"].includes(selected)) && !available.some(t=>t.id===selected)) {
      selected=available.find(t=>t.status==="waiting")?.id || available.find(t=>t.status==="running")?.id || available[0]?.id || (journal?"intake":null);
      runId=null;
    }
    task.value=selected || "";
    filters.hidden=!task.options.length;
    // New arrivals in another task must not reset scroll, filters or an open response.
    if(loadedKey && loadedKey===keyForSelection()) {
      if(["intake","stats"].includes(selected)) reload?.();
      return;
    }
    load();
  }
  function keyForSelection() {
    return JSON.stringify([section,selected,tasks.find(t=>t.id===selected)?.run_id]);
  }
  function renderChecks({checks,events=[],policies=[]}) {
    const log=el("div",null,"factory-log");
    const outcomes={rejected:"Отказ",supplement:"Дополнение",accepted:"Принято",ignored:"Пропущено",dismissed:"Без задачи",
      failed:"Сбой запуска",finding:"Найдена причина",follow_up:"Сопутствующий дефект",retry:"Повтор",cancel:"Снята",blocked:"Приостановка"};
    function receipt(event) {
      const row=el("details",null,"log-receipt");
      row.dataset.receipt=event.id;
      row.dataset.status=event.status;
      const title=el("summary");
      title.append(el("small",new Date(event.created*1000).toLocaleString("ru-RU")),
        el("strong",outcomes[event.status] || event.status),el("span",(event.detail || "").split("\n")[0].slice(0,120)));
      row.append(title,el("p",event.detail));
      if(event.status==="follow_up" && event.reason) row.append(taskLink(event.reason,"Исходная задача"));
      else if(event.reason && event.reason!==event.detail) row.append(el("p",event.reason));
      if(event.task_id && !tasks.some(t=>t.id===event.task_id && t.check_id===event.check_id))
        row.append(btn("К задаче",()=>go(pid,"graph",event.task_id)));
      return row;
    }
    const byCheck=new Map(checks.map(c=>[c.id,[]])),other=[];
    for(const e of events) (byCheck.get(e.check_id) || other).push(e);
    if(!checks.length && !events.length) log.append(el("p","В Intake пока нет уведомлений и проверок.","muted"));
    for(const check of checks) {
      const row=el("article"), top=el("div");
      row.dataset.status=check.status;
      top.append(el("strong",labels[check.status] || check.status),el("small",new Date(check.started*1000).toLocaleString("ru-RU")));
      const tokens=check.input_tokens!=null?" · "+check.input_tokens+" / "+(check.output_tokens ?? "?")+" ток.":"";
      row.append(top);
      if(check.model || tokens) row.append(el("small",(check.model || "")+tokens));
      const entries=byCheck.get(check.id);
      for(const event of entries.reverse()) row.append(receipt(event));
      if(!entries.some(event=>event.status==="follow_up")) row.append(el("p",check.detail || "Идёт проверка источника…"));
      for(const t of tasks.filter(t=>t.check_id===check.id)) {
        row.append(btn("#"+t.number+" · "+t.title.split("\n")[0]+" · "+(t.run_id?"Журнал запуска":"Открыть задачу"),()=>{
          if(!t.run_id) return go(pid,"graph",t.id);
          task.value=selected=t.id;
          runId=t.run_id;
          load();
        }));
      }
      log.append(row);
    }
    const history=el("details"), receipts=el("details");
    history.append(el("summary","Изменения политики Intake · "+policies.length));
    for(const {revision,created,options:o} of policies) {
      const row=el("details");
      row.append(el("summary","№"+revision+" · "+new Date(created*1000).toLocaleString("ru-RU")+" · "+
        (o.mode==="launch"?"Автозапуск":"Только создание")+" · "+(o.automation || "manual")),
        el("pre",JSON.stringify(o,null,2)));
      history.append(row);
    }
    if(other.length) {
      receipts.append(el("summary","Остальные поступления и решения · "+other.length),...other.map(receipt));
      receipts.open=other.some(e=>["rejected","failed","supplement"].includes(e.status));
      log.append(receipts);
    }
    log.append(history);
    const opened=new Set([...content.querySelectorAll("[data-receipt][open]")].map(node=>node.dataset.receipt));
    for(const node of log.querySelectorAll("[data-receipt]")) if(opened.has(node.dataset.receipt)) node.open=true;
    content.replaceChildren(log);
  }
  async function load() {
    loadedKey=keyForSelection();
    showRelated();
    clearTimeout(timer);
    const ticket=++generation;
    const live=()=>ticket===generation && root.isConnected && !stopped;
    reload=null;
    content.replaceChildren();
    message.textContent="";
    runs.hidden=true;
    open.hidden=!selected || ["intake","stats"].includes(selected);
    address();
    if(section==="reports" && !selected) {
      const empty=runReports({demo},null,live);
      empty.completion.append(completion);
      content.append(empty.section);
      return;
    }
    message.textContent="Загрузка…";
    try {
      if(selected==="stats") {
        let request=0,last;
        statsOffset=0;
        const openStatsRun=row=>{
          if(!tasks.some(t=>t.id===row.task_id)) return go(pid,"graph",row.task_id,row.run_id,{section:"log"});
          task.value=selected=row.task_id;
          runId=row.run_id;
          load();
        };
        reload=async()=>{
          const id=++request;
          try {
            const data=demo?{counts:{runs:0}}:await api("/projects/"+enc(pid)+"/factory-stats?offset="+statsOffset);
            if(!live() || id!==request) return;
            message.textContent="";
            const key=JSON.stringify(data);
            if(key!==last) {
              content.replaceChildren(btn("Journal · Инциденты",()=>show("journal")),factoryStats(data,{el,btn,open:openStatsRun,offset:statsOffset,
                page:value=>{statsOffset=value;reload();}}));
              last=key;
            }
          } catch(e) {if(live()) message.textContent=e.message;}
        };
        return reload();
      }
      if(selected==="intake") {
        let request=0,last;
        reload=async()=>{
          const id=++request;
          try {
            const data=await api("/projects/"+enc(pid)+"/factory");
            if(!live() || id!==request) return;
            message.textContent="";
            const key=JSON.stringify([data.checks,data.events,data.policies,tasks.map(t=>[t.id,t.run_id,t.title])]);
            if(key!==last) {renderChecks(data);last=key;}
          } catch(e) {if(live()) message.textContent=e.message;}
        };
        return reload();
      }
      const history=await api("/tasks/"+enc(selected)+"/runs");
      if(!live()) return;
      if(!history.length) {message.textContent="Задача ещё не запускалась.";return;}
      runs.replaceChildren(...history.map((r,i)=>{
        const option=new Option(runLabel(r,history.length-i),r.run_id);
        option.dataset.created=r.created_at;
        return option;
      }));
      if(!history.some(r=>r.run_id===runId)) runId=history[0].run_id;
      runs.value=runId;
      showRelated();
      runs.hidden=history.length<2;
      address();
      const path="/runs/"+enc(runId);
      let refresh;
      if(section==="reports") {
        const reports=runReports({api,btn,demo},path,live);
        reports.completion.append(completion);
        content.append(reports.section);
        refresh=async()=>{
          const state=await api(path);
          if(live()) reports.update(state);
          return ["running","waiting"].includes(state.status);
        };
      } else {
        const logs=el("div",null,"mon-live-log"), list=el("ol",null,"mon-list");
        logs.append(list);
        content.append(logs);
        const taskId=selected;
        const logSource=async()=>{
          const {events=[]}=await api("/projects/"+enc(pid)+"/factory");
          const source=events.find(e=>e.task_id===taskId && ["accepted","finding","follow_up"].includes(e.status));
          return source ? new Date(source.created*1000).toLocaleString("ru-RU")+"\n\n"+source.detail :
            "Исходная запись отсутствует в доступной истории Intake.";
        };
        const journal=sessionJournal(logs,list,{api,live,updateUrl:address,logSource,openTask:id=>go(pid,"graph",id),
          toDecision:()=>go(pid,"graph",selected,runId,{focus:"decision"})},path,logRow);
        let cursor=0;
        refresh=async()=>{
          let rows;
          do {
            const data=await api(path+"/events?after="+cursor);
            if(!live()) return false;
            rows=Array.isArray(data)?data:data.events;
            if(rows.length || !cursor) journal.append(rows);
            cursor=rows.at(-1)?.id ?? cursor;
          } while(rows.length===1000);
          return tasks.some(t=>t.run_id===runId && ["running","waiting"].includes(t.status));
        };
      }
      async function poll() {
        try {
          const more=await refresh();
          if(!live()) return;
          message.textContent="";
          if(more) timer=setTimeout(poll,2600);
        } catch(e) {
          if(live()) {message.textContent=e.message;timer=setTimeout(poll,6000);}
        }
      }
      poll();
    } catch(e) {if(live()) message.textContent=e.message;}
  }
  return {map,tools,library,completion,update,
    choosing:open=>presets.setAttribute("aria-expanded",String(open)),
    destroy(){stopped=true;clearTimeout(timer);journal?.destroy();}};
}
