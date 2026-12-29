import {inspectFactory} from "./factory-readiness.js";
import {mountGraph} from "./graph.js";
import {activeStep,preparingEnvironment,preparationBar} from "./run-markers.js";
import {confirmAction,icon} from "./shell.js";
import {phaseNames,environmentTitle} from "./transition-plan.js";
import {indexTasks} from "./desktop.js";
import {factoryPanels} from "./factory-panels.js";
import {boardHistory} from "./factory-history.js";

const states={cancelled:"Снята",running:"В работе",waiting:"Ждёт решения",created:"Ручной запуск",queued:"В очереди",failed:"Ошибка",stopped:"Остановлена",done:"Завершена"};
const intake={open:"Приём открыт",closed:"Приём завершён",working:"Идёт проверка",paused:"Приём на паузе",
  full:"Очередь заполнена",filled:"Пакет принят",error:"Ошибка проверки",off:"Intake выключен",idle:"Ожидает запуска"};

export async function mountFactoryBoard(root,{el,btn,api,project,go,demo,drawSidebar,openFactory,setGraph}) {
  const pid=project.id, base="/projects/"+encodeURIComponent(pid);
  root.append(el("p","Загружаем карту фабрики…","muted"));
  let models=[];
  const initial=await api(base+"/factory-board");
  if(!root.isConnected) return ()=>{};
  const top=el("header",null,"flow-head"), stats=el("div",null,"flow-stats"), alerts=el("div",null,"flow-alerts");
  const extra=el("div",null,"flow-extra");
  root.className="factory-board command-center";
  alerts.setAttribute("role","status");
  root.replaceChildren(top,alerts);
  const expanded=new Set();
  let state, editor, timer, nextReminder=Infinity, stopped=false, seq=0, signature="", mapKey="", live=[],version, day;
  const panels=factoryPanels(root,{el,btn,api,go,pid,demo,editor:()=>editor});
  const {tools,library,completion}=panels;
  const area=el("div");
  // A new factory version remounts the graph after a settings edit.
  const factoryView={};
  const withHistory=boardHistory(api,base,()=>editor?.refreshFactoryView(),()=>stopped || !root.isConnected);
  panels.map.append(area,extra);
  const open=t=>go(pid,"graph",t.id,t.run_id || "");
  function chip(t,step) {
    const b=btn("#"+t.number,()=>open(t),"flow-chip run-marker");
    b.dataset.status=t.status;
    if(t.status==="running") b.dataset.executing="";
    if(t.epic_id) b.append(el("span",t.epic_id,"flow-epic"));
    if(t.story_id) b.append(el("span",t.story_id));
    const parent=t.parent_task_id && state.tasks.find(item=>item.id===t.parent_task_id);
    if(t.parent_task_id) b.append(el("small",parent?"из #"+parent.number:"Связана"));
    else if(!t.run_id) b.append(el("small",t.notice?"Уведомл.":"Сервер"));
    if(t.status==="waiting") b.append(" Ⅱ");
    if(t.version && version!==t.version) b.append(el("small","v"+t.version));
    const at=new Date(t.started*1000);

    const source=t.parent_task_id ? "Сопутствующий дефект"+(parent?" из задачи #"+parent.number:"") :
      t.notice?"Уведомление":"Проверка источника";
    const info=["#"+t.number+" · "+states[t.status],t.title.split("\n")[0],
      [phaseNames[t.phase],step,t.epic_id,t.story_id].filter(Boolean).join(" · "),
      source+" · "+at.toLocaleString("ru-RU"),
      t.version?"Карта v"+t.version:null].filter(Boolean).join("\n");
    b.dataset.help=info;
    b.setAttribute("aria-label",info);
    b.dataset.id=t.id;
    b.dataset.started=String(t.started);
    const refresh=()=>{
      const minutes=Math.max(0,Math.floor((Date.now()/1000-t.started)/60));
      b.dataset.help=info+"\nС момента приёма · "+minutes+" мин";
    };
    b.addEventListener("pointerenter",refresh);
    b.addEventListener("focus",refresh);
    if(!step && t.phase && !phaseNames[t.phase]) b.title=info;
    return b;
  }
  function decorate(route) {
    extra.replaceChildren();
    const lanes=new Map([...route.children].map(node=>[node.dataset.lane,node]));
    const first=[...lanes.keys()].find(id=>id!=="monitoring");
    const groups=new Map();
    for(const t of live) {
      let key=t.phase==="complete"?"commit":t.phase;
      if(!t.run_id) key=first;
      if(!lanes.has(key)) key="other";
      if(!groups.has(key)) groups.set(key,[]);
      groups.get(key).push(t);
    }
    const monitor=lanes.get("monitoring");
    if(monitor){
      const note=el("div",null,"lane-markers flow-stack");
      const {options:o,runtime:r,next_at}=state;
      const status=el("small",intake[r.status],"flow-status");
      status.dataset.intake=r.status;
      if(r.status==="open" && o.notifications && !o.enabled) status.textContent="Ожидает уведомления";
      if(r.status!=="idle") note.append(status);
      const lines=[];
      if(o.intake==="batch") lines.push(r.accepted+" / "+o.batch_size+" задач");
      if(next_at && r.status==="open") lines.push("Проверка в "+new Date(next_at*1000).toLocaleTimeString("ru-RU",{hour:"2-digit",minute:"2-digit"}));
      note.append(...lines.map(line=>el("small",line)));
      if(note.childElementCount) monitor.querySelector(".lane-content").append(note);
    }
    for(const [key,items] of groups) {
      const lane=lanes.get(key);
      const stack=el("div",null,"lane-markers flow-stack");
      if(lane) lane.querySelector(".lane-content").append(stack);
      else {
        extra.append(el("small","Вне текущей карты · откройте задачу для просмотра её версии"),stack);
      }
      const here=items.filter(t=>t.run_id && ["running","waiting"].includes(t.status));
      if(here.length && lane){
        const head=lane.querySelector("h4");
        head.append(el("span",String(here.length),"flow-count"));
        head.dataset.occupied=here.some(t=>t.status==="running")?"running":"waiting";
      }
      for(const t of here) {
        const step=activeStep(t.phase,{stage:t.stage,reviewer:t.reviewer,check:t.check_name},{kind:t.decision});
        const preparing=preparingEnvironment(t.stage,t.decision);
        const bar=preparing ? preparationBar(lane) : step && lane?.querySelector('[data-step="'+CSS.escape(step)+'"]');
        if(bar && bar.dataset.runState!=="running") bar.dataset.runState=t.status;
        stack.append(chip(t,preparing ? environmentTitle : bar?.textContent));
      }
      for(const status of ["queued","created","failed","stopped"]) {
        const group=items.filter(t=>t.status===status);
        if(!group.length) continue;
        const id=key+status;
        const toggle=btn(states[status]+" · "+group.length,()=>{
          if(expanded.has(id)) expanded.delete(id); else expanded.add(id);
          editor.updateMonitoring(monitoring());
        },"flow-expand");
        toggle.setAttribute("aria-expanded",String(expanded.has(id)));
        if(group.length>4) toggle.append(expanded.has(id)?"  ▴":"  ▾");
        else toggle.disabled=true;
        stack.append(toggle,...group.slice(0,expanded.has(id)?group.length:4).map(t=>chip(t)));
      }
    }
  }
  function monitoring(){return {...state.options,...state.runtime,next_at:state.next_at};}
  function versions() {
    const modal=el("dialog",null,"flow-versions"), head=el("header");
    head.append(el("h2","Версии фабрики"),btn("Закрыть",()=>modal.close()));
    modal.append(head,el("p","Версия сохраняет карту фаз и инструкции агентов. Настройки приёма остаются прежними."));
    const error=el("p",null,"factory-error");
    modal.append(error);
    const pending=live.filter(t=>!t.run_id);
    for(const v of state.versions){
      const row=el("div",null,"flow-version");
      const current=v.version===version;
      const apply=btn(current?"Применить к ожидающим · "+pending.length:"Восстановить",async()=>{
        if(!await confirmAction(modal,current?"Обновить ожидающие задачи?":"Восстановить v"+v.version+"?",
          current?"Будут заменены карты и инструкции всех задач фабрики без запусков, включая их индивидуальные правки.":
          "Сохранится новая версия для следующих задач. Уже созданные задачи останутся на своих версиях.",current?"Применить":"Восстановить")) return;
        try {await control(current?"apply":"restore",v.version);modal.close();}
        catch(e){error.textContent=e.message;}
      });
      apply.disabled=current && !pending.length;
      row.append(el("strong","v"+v.version+(current?" · текущая":"")),el("small",new Date(v.created*1000).toLocaleString("ru-RU")),apply);
      modal.append(row);
    }
    root.append(modal);
    modal.onclose=()=>modal.remove();
    modal.showModal();
  }
  async function archive(){
    const modal=el("dialog",null,"factory factory-inspect");
    modal.setAttribute("aria-label","История фабрики");
    const head=el("header"), rows=el("section");
    head.append(el("h2","История фабрики"),btn("Закрыть",()=>modal.close()));
    modal.append(head,rows);root.append(modal);modal.onclose=()=>modal.remove();modal.showModal();
    let offset=0;
    const more=btn("Показать ещё",page);
    async function page(){
      const data=await api(base+"/factory-board?offset="+offset);
      offset+=data.tasks.length;
      for(const t of data.tasks.reverse()){
        const delivery=t.commit_sha?(t.integrated?"Включено в базу":"Готова ветка")+" · "+t.commit_sha.slice(0,10):states[t.status];
        const line=el("p");
        line.append(btn("#"+t.number+" · "+t.title.split("\n")[0],()=>open(t)),el("small"," "+delivery+" · v"+t.version+" · Intake "+t.policy));
        if(t.parent_task_id) line.append(btn("Исходная задача",()=>open({id:t.parent_task_id})));
        rows.append(line);
      }
      if(!offset)rows.append(el("p","Завершённых задач пока нет."));
      more.hidden=!data.more;rows.append(more);
    }
    await page();
  }
  function draw(data) {
    if(stopped || !root.isConnected) return;
    if(data.delta && state){
      const combined=new Map(state.tasks.map(t=>[t.id,t]));
      for(const t of data.tasks)combined.set(t.id,t);
      const all=[...combined.values()].sort((a,b)=>a.number-b.number);
      const terminal=t=>["done","stopped","cancelled"].includes(t.status);
      data.tasks=[...all.filter(t=>!terminal(t)),...all.filter(terminal).slice(-50)];
    }
    day=new Date().toDateString();
    const sig=day+JSON.stringify(data);
    if(sig===signature) return;
    signature=sig;
    state=data;
    version=data.versions[0]?.version;
    live=data.tasks.filter(t=>!["done","stopped","cancelled"].includes(t.status));
    const {options:o,runtime:r}=state;
    const sidebar=[...data.other,...state.tasks.map(t=>({...t,prompt:t.title,factory:true}))];
    indexTasks(pid,sidebar);
    project.factory_enabled=o.phase_enabled;
    project.factory_name=o.name;
    drawSidebar(sidebar);
    const heading=el("h1",o.name || "Фабрика");
    heading.title=[o.name || "Фабрика",o.description].filter(Boolean).join("\n\n");
    top.replaceChildren(heading);
    if(version) {
      const history=btn("v"+version,versions,"flow-version-btn");
      history.title="Версии карты фаз и инструкций агентов";
      history.setAttribute("aria-label","Версии фабрики · v"+version);
      history.setAttribute("aria-haspopup","dialog");
      top.append(history);
    }
    const actions=el("div",null,"flow-actions");
    top.append(stats,actions);
    const running=live.filter(t=>t.status==="running").length;
    const waiting=live.filter(t=>t.status==="waiting").length;
    const queued=live.filter(t=>t.status==="queued").length;
    const today=new Date().toDateString();
    const done=data.today ?? data.tasks.filter(t=>t.status==="done" && new Date(t.updated_at).toDateString()===today).length;
    stats.replaceChildren();
    for(const [name,n] of [["В работе",running],["В очереди",queued],["Ждут решения",waiting],["Готово сегодня",done]]){
      if(!n) continue;
      const target=live.find(t=>t.status===({"В работе":"running","В очереди":"queued","Ждут решения":"waiting"})[name]);
      const stat=btn(name+" ",target?()=>open(target):archive);
      stat.dataset.status=target?.status || "done";
      stat.append(el("strong",String(n)));stats.append(stat);
    }
    if(!demo){
      const inspect=btn("Готовность",()=>inspectFactory(root,{api,base,el,btn}));
      actions.append(inspect);
      if(data.tasks.some(t=>["done","cancelled","stopped"].includes(t.status)))actions.append(btn("История",archive));
    }
    if(version && !demo && (queued || r.queue_paused)) {
      const pause=btn(r.queue_paused?"Возобновить очередь":"Пауза очереди",()=>control(r.queue_paused?"resume_queue":"pause_queue"));
      pause.title=r.queue_paused?"Разрешить запуск следующих задач":"Отложить запуск следующих задач. Текущие продолжат работу.";
      actions.append(pause);
    }
    if(o.phase_enabled && !demo) {
      if(r.receiving) {
        const pause=btn("Пауза приёма",()=>control("pause"));
        pause.title="Остановить поступление новых задач. Очередь и текущие запуски продолжат работу.";
        actions.append(pause);
      } else {
        const start=btn(r.status==="filled"?"Открыть следующий пакет":"Запуск",()=>control("start"),"primary");
        start.prepend(icon("play"));
        start.disabled=(!o.notifications && !o.enabled && !o.watch_fixes) || r.status==="working";
        const channels=[o.notifications && "приём уведомлений",o.enabled && "мониторинг каждые "+o.interval+" мин",o.watch_fixes && "контроль исправлений"].filter(Boolean);
        start.title=!channels.length?"Выберите источник в Intake":r.status==="working"?
          "Дождитесь окончания проверки":"Запустить "+channels.join(" и ");
        actions.append(start);
        if(o.watch_fixes && r.started_at && !r.paused)
          actions.append(btn("Пауза наблюдения",()=>control("pause")));
      }
    }
    const notices=[];
    if(demo) notices.push("Демо · Фоновая работа и запуск агентов доступны в локальном Composer.");
    if(r.error) notices.push(r.error);
    if(r.warning) notices.push(r.warning);
    if(!o.phase_enabled) notices.push("Выберите Intake в строке «Вне маршрута», чтобы настроить приём задач.");
    if(o.phase_enabled && !o.notifications && !o.enabled && !o.watch_fixes) notices.push("Включите в Intake приём уведомлений, мониторинг или контроль исправлений.");
    if(queued && !r.queue_paused && (r.available===0 || r.available==null && data.occupied>=o.parallel)) notices.push("Очередь ждёт свободного места · занято "+data.occupied+" из "+o.parallel+".");
    alerts.textContent=notices.join(" ");
    if(r.queue_paused) {
      const pause=el("span","Автозапуск на паузе.","flow-paused");
      alerts.append(notices.length?" ":"",pause);
      if(running) alerts.append(" Текущие задачи продолжают работу.");
    }
    if(live.some(t=>t.version && t.version!==version))
      alerts.append(el("span"," Есть задачи прежних версий. Их этапы показаны по совпадающим фазам.","flow-map-notice"));
    const needs=live.filter(t=>["waiting","failed"].includes(t.status));
    nextReminder=Infinity;
    for(const t of needs.slice(0,4)){
      const line=el("div",null,"flow-action");
      const overdue=Date.now()-Date.parse(t.updated_at)>3600000*(o.wait_hours || 24);
      if(!overdue && t.updated_at)nextReminder=Math.min(nextReminder,Date.parse(t.updated_at)+3600000*(o.wait_hours||24));
      if(t.status==="failed" || overdue)line.dataset.error="";
      if(t.run_id && !overdue && t.decision!=="base_changed") line.dataset.inDashboard="";
      line.append(el("span","#"+t.number+" · "+(overdue?"Долго ждёт · ":"")+
        (t.error || t.question || t.decision || states[t.status])));
      if(t.decision==="base_changed")line.append(btn("Перезапустить на новой базе",async()=>{
        if(await confirmAction(root,"Начать новый запуск на текущей базе?","Предыдущий коммит и журнал сохранятся. Все этапы и проверки будут выполнены заново.","Перезапустить"))
          draw(await api(base+"/factory-control",{action:"restart_base",task_id:t.id,run_id:t.run_id,decision_id:t.decision_id}));
      }));
      if(t.run_id)line.append(btn(t.status==="waiting"?"К решению":"Открыть запуск",()=>open(t)));
      else {
        line.append(btn("Повторить запуск",()=>control("retry",null,t.id)),btn("Снять с очереди",async()=>{
          if(await confirmAction(root,"Снять задачу #"+t.number+" с очереди?","История приёма сохранится.","Снять"))
            await control("cancel",null,t.id);
        }));
      }
      alerts.append(line);
    }
    if(needs.length>4)alerts.append(el("small","Ещё требуют внимания · "+(needs.length-4)));
    const key=JSON.stringify([data.config,version]);
    if(!editor || mapKey!==key){
      editor?.destroy();
      area.replaceChildren();tools.replaceChildren();library.replaceChildren();completion.replaceChildren();
      panels.choosing(false);
      mapKey=key;
      editor=mountGraph(area,{config:data.config,projectId:pid,api,models,demo,monitoring:monitoring(),
        factory:openFactory,decorate,factoryTasks:()=>live,factoryView,boardData:()=>demo?state:withHistory(state),openTask:open,
        toolsHost:tools,showZoomReset:false,onSave:()=>schedule(200),
        libraryHost:library,completionHost:completion,onChoosing:panels.choosing});
      editor.isFactoryBoard=true;
      setGraph(editor);
    }else editor.updateMonitoring(monitoring());
    panels.update(data.tasks);
  }
  async function control(action,version,task_id){
    ++seq;
    draw(await api(base+"/factory-control",{action,version,task_id}));
    schedule();
  }
  function schedule(ms=3200){
    clearTimeout(timer);
    if(!stopped) timer=setTimeout(refresh,ms);
  }
  async function refresh(){
    if(stopped) return;
    const ticket=++seq;
    const busy=()=>editor?.isEditing() || document.querySelector("dialog[open]");
    try {
      if(busy()) return;
      if(Date.now()>nextReminder)signature="";
      const sameDay=day===new Date().toDateString();
      const last=sameDay && signature && state.stamp;
      const data=await api(base+"/factory-board"+(last?"?since="+last+"&delta=1":""));
      if(ticket===seq && !busy() && !data.unchanged) draw(data);
    }catch(e){if(!stopped){alerts.textContent="Не удалось обновить карту. "+e.message;signature="";}}
    finally{schedule();}
  }
  function closed(){schedule(150);}
  draw(initial);
  api("/models").then(data=>{models=data;if(!stopped) editor.updateModels(models);}).catch(()=>{});
  document.addEventListener("close",closed,true);
  schedule();
  return ()=>{stopped=true;panels.destroy();clearTimeout(timer);editor?.destroy();document.removeEventListener("close",closed,true);};
}
