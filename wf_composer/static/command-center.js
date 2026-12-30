import {mountGraph} from "./graph.js";
import {mountMonitor,commandInspector,explorer,PANEL_NAMES} from "./monitor.js";
import {runReports} from "./run-reports.js";
import {icon} from "./shell.js";
import {factoryMapToggle,reflectRun} from "./desktop.js";

const esc=encodeURIComponent;
const statuses={running:"В работе",waiting:"Ожидает решения",done:"Завершён",failed:"Ошибка",stopped:"Остановлен"};
const count=new Intl.NumberFormat("ru-RU");

function telemetry(ctx,runId,hasActiveRun) {
  const {el,btn,api,task}=ctx;
  const bar=el("section",undefined,"command-telemetry");
  bar.popover="auto";
  bar.setAttribute("aria-label",runId?"Телеметрия запуска":"Телеметрия задачи");
  function metric(label) {
    const box=el("div",undefined,"metric"), value=el("strong","…");
    box.append(el("span",label),value); bar.append(box); return value;
  }
  const tokens=metric("ТОКЕНЫ · ВХОД / ВЫХОД");
  const tokenShare=el("progress",undefined,"segmented-meter");
  tokenShare.max=1; tokenShare.hidden=true;
  tokenShare.title="Доля входных токенов в общем числе";
  tokenShare.setAttribute("aria-label",tokenShare.title);
  tokens.after(tokenShare);
  const trees=metric("АКТИВНЫЕ WORKTREE"), elapsed=metric("ВРЕМЯ");
  trees.textContent="0"; elapsed.textContent="—";
  const presets=el("div",undefined,"command-preset");
  const actions=el("div",undefined,"run-actions");
  let state=null,loading=false,metricsRevision,requesting=false;
  async function refresh() {
    if(loading) return;
    loading=true;
    try {
      const query=new URLSearchParams(runId?{run_id:runId}:{task_id:task.id});
      const {total}=await api("/analytics?"+query);
      function tokenCount(n,unknown) { return (unknown?"≥ ":"")+count.format(n); }
      tokens.replaceChildren(tokenCount(total.input_tokens,total.unknown_input_calls), el("em"," / "),
        tokenCount(total.output_tokens,total.unknown_output_calls));
      const knownTokens=total.input_tokens+total.output_tokens;
      tokenShare.hidden=Boolean(total.unknown_input_calls || total.unknown_output_calls);
      tokenShare.value=knownTokens ? total.input_tokens/knownTokens : 0;
      const partial=total.partial_calls || [];
      const active=partial.filter(x=>x.status==="running").length;
      const hint=[active && "В работе "+active, partial.length>active && "Неполные данные "+(partial.length-active)].filter(Boolean);
      if(hint.length)tokens.append(el("small",hint.join(" · "),"partial-usage"));
      tokens.title=["Вызовы агентов · "+count.format(total.calls),
        "Из кеша · "+count.format(total.cached_input_tokens||0)+" ("+Math.round(100*(total.cached_input_tokens||0)/(total.input_tokens||1))+"%)",
        ...partial.map(x=>"№"+x.number+" · "+x.phase+" · "+(x.status==="running"?"в работе":"нет финальных счётчиков")),
        partial.length?"≥ Учтены последние известные значения":""].filter(Boolean).join("\n");
    } catch {
      tokens.textContent="—"; tokenShare.hidden=true; metricsRevision=undefined;
    } finally { loading=false; }
  }
  function control(label,action) {
    const button=el("button",label,action);
    button.type="button";
    button.onclick=async()=>{
      if(requesting) return;
      requesting=true; update(state);
      try { state=await api("/runs/"+esc(runId)+"/control",{action}); }
      catch(error){if(ctx.live()) ctx.notice(error.message);}
      finally { requesting=false; if(ctx.live()) update(state); }
    };
    return button;
  }
  const pause=control("Приостановить","pause"), stop=control("Остановить","stop");
  pause.title="Приостановить перед следующей операцией"; stop.title="Завершить запуск перед следующей операцией";
  const interrupt=control("Прервать чтение Pi","interrupt_read");
  interrupt.hidden=true;
  const cancelRead=interrupt.onclick;
  interrupt.onclick=()=>{if(confirm("Прервать текущий вызов Pi? Для продолжения потребуется повторить этот вызов."))cancelRead();};
  const indicator=el("span",undefined,"run-indicator");
  const edit=btn("Этапы",()=>ctx.selectRun("draft"));
  edit.prepend(icon("settings-2"));
  edit.title="Открыть настройки фаз задачи";
  let launch;
  if(runId) actions.append(indicator,pause,interrupt,stop);
  else {
    launch=btn("Запустить задачу",ctx.launch,"primary"); launch.prepend(icon("play"));
    launch.disabled=true; actions.append(launch);
    if(hasActiveRun) actions.append(btn("К текущему запуску",()=>ctx.selectRun("")));
  }
  function update(next) {
    state=next;
    const active=["running","waiting"].includes(state.status);
    const supported=Object.hasOwn(state,"pending_control");
    interrupt.hidden=!state.activity?.can_interrupt;
    pause.hidden=state.status!=="running" || !supported;
    stop.hidden=!active || !supported;
    const delivering=state.phase==="complete" && state.status==="running";
    pause.disabled=requesting || Boolean(state.pending_control) || delivering;
    stop.disabled=requesting || state.pending_control==="stop" || delivering;
    edit.hidden=active;
    indicator.dataset.state=state.status;
    indicator.textContent=state.pending_control==="stop"?"Остановка запрошена":state.pending_control==="pause"?"Пауза запрошена":statuses[state.status] || state.status;
    trees.textContent=String(state.worktree_count ?? Number(active && Boolean(state.base_sha)));
    trees.title=state.git_branch || "";
    const end=active?Date.now():Date.parse(state.updated_at);
    const secs=Math.max(0,Math.floor((end-Date.parse(state.created_at))/1000));
    elapsed.textContent=Number.isFinite(secs)?[Math.floor(secs/3600),Math.floor(secs/60)%60,secs%60].map(n=>String(n).padStart(2,"0")).join(":"):"—";
    if(bar.matches(":popover-open") && !loading && (metricsRevision!==state.revision || state.status==="running")) {
      metricsRevision=state.revision; refresh();
    }
  }
  const more=el("button",undefined,"run-more");
  more.type="button";
  more.title=runId?"Сведения о запуске":"Сведения о задаче";
  more.setAttribute("aria-label",more.title);
  more.append(icon("ellipsis"));
  more.popoverTargetElement=bar;
  actions.append(more);
  bar.addEventListener("beforetoggle",e=>{
    if(e.newState!=="open") return;
    const rect=more.getBoundingClientRect();
    bar.style.top=Math.max(8,rect.bottom+6)+"px";
    bar.style.right=Math.max(8,innerWidth-rect.right)+"px";
    refresh();
  });
  return {bar,presets,actions,edit,update,found(row){
    hasActiveRun=true;
    launch.hidden=true;
    actions.prepend(btn(row.status==="waiting"?"К решению":"Открыть запуск",()=>ctx.selectRun(row.run_id,"graph"),"primary"));
  },editorReady(choosing=false){launch.disabled=hasActiveRun || choosing;}};
}

function draftHierarchy(ctx,initialEdit,initialTree,onStory) {
  const {el,btn}=ctx;
  const element=el("section",undefined,"task-stories");
  element.tabIndex=0; element.dataset.commandZone="stories"; element.setAttribute("aria-label","Story задачи");
  const header=el("header"), title=el("h3","Story"), count=el("small"), list=el("div",undefined,"story-list"), editor=el("div");
  let editing=false,release=null, commands=[];
  let selected=new URLSearchParams(location.hash.slice(1)).get("story");
  const toggle=btn("Редактировать иерархию",()=>showEditor(!editing));
  title.append(count); header.append(title,toggle); element.append(header,list,editor);
  function showEditor(value) {
    editing=value; list.hidden=value; editor.hidden=!value;
    toggle.textContent=value?"К списку Story":"Редактировать иерархию";
    if(value && !release) release=mountMonitor(editor,{...ctx,view:"hierarchy",onChange:draw});
  }
  function draw(tree) {
    onStory(selected,tree);
    const epics=tree.draft ?? tree.accepted;
    count.textContent=String(epics.reduce((n,e)=>n+e.stories.length,0));
    commands=[]; list.replaceChildren();
    if(tree.draft) list.append(el("p","Черновик иерархии"));
    if(!epics.length) list.append(el("p","Добавьте Epic и Story или запросите разбиение у агента."));
    for(const epic of epics){
      const group=el("section"), heading=el("h4");
      heading.append(el("small",epic.id),epic.title); group.append(heading); list.append(group);
      for(const story of epic.stories){
        const row=el("details"), summary=el("summary"); summary.append(el("small",story.id),story.title);
        row.append(summary,el("p",story.description || "Описание отсутствует.")); group.append(row);
        row.name="current-story"; row.dataset.story=story.id; row.open=selected===story.id;
        function selectStory(){
          selected=story.id; saveSelection("story",selected); onStory(selected);
        }
        summary.addEventListener("click",selectStory);
        summary.addEventListener("focus",selectStory);
        commands.push({label:"Story · "+story.id+" · "+story.title,action:()=>{
          showEditor(false); row.open=true; summary.focus();
        }});
      }
    }
  }
  element.addEventListener("keydown",event=>{
    if(editing || event.ctrlKey || event.altKey || event.metaKey) return;
    const down=["j","ArrowDown"].includes(event.key),up=["k","ArrowUp"].includes(event.key);
    if(!down && !up) return;
    const rows=[...list.querySelectorAll("summary")];
    if(!rows.length) return;
    event.preventDefault();
    const i=rows.indexOf(document.activeElement);
    const target=rows[Math.max(0,Math.min(rows.length-1,i+(down?1:-1)))];
    target.parentElement.open=true; target.focus();
  });
  draw(initialTree); showEditor(initialEdit);
  function select(id) {
    selected=id;
    saveSelection("story",id);
    for (const row of list.querySelectorAll("details")) row.open=row.dataset.story===id;
  }
  return {element,select,commands:()=>commands,dispose:()=>release?.(),openEditor:()=>{
    showEditor(true);
    toggle.focus();
    element.scrollIntoView({block:"start"});
  }};
}

function saveSelection(key,value){
  const params=new URLSearchParams(location.hash.slice(1)); params.set(key,value);
  history.replaceState(history.state,"","#"+params);
}

export async function mountCommandCenter(root,ctx) {
  const {el,api,project}=ctx, base="/tasks/"+esc(ctx.task.id);
  let task=ctx.task;
  // Only the direct continuation of a successful task creation has no history yet.
  // Reloads and deep links always read persisted state, even in the picker.
  const runs=ctx.fresh ? [] : await api(base+"/runs");
  // Older local servers provide intake provenance only on the factory board.
  if(task.factory_version!=null && !task.factory_intake && !ctx.demo) {
    const board=await api("/projects/"+esc(project.id)+"/factory-board").catch(()=>null);
    const row=board?.tasks.find(t=>t.id===task.id);
    if(row) task={...task,factory_intake:{started:row.started,revision:row.policy,
      source:row.parent_task_id ? "followup" : row.notice ? "notifications" : "schedule"}};
  }
  if(!ctx.live()) return;
  const useDraft=ctx.runId==="draft" || ctx.view==="hierarchy";
  const run=useDraft?null:runs.find(item=>item.run_id===ctx.runId) ?? runs[0];
  const bar=telemetry(ctx,run?.run_id,runs.some(r=>["running","waiting"].includes(r.status)));
  const context=el("div",undefined,"run-context");
  if(runs.length){
    const options=[["draft","Настройки фаз"],...runs.map(r=>[r.run_id,
      [new Date(r.created_at).toLocaleString("ru-RU"),statuses[r.status] || r.status,r.run_id.slice(0,8)].join(" · ")])];
    const picker=ctx.field("Запуск","select",{items:options,value:run?.run_id || "draft"});
    picker.input.onchange=()=>ctx.selectRun(picker.input.value,root.dataset.section).catch(e=>{picker.input.value=run?.run_id || "draft";ctx.notice(e.message);});
    context.append(picker.wrap);
  }
  root.classList.add("command-center");
  const canvas=el("div"), library=el("div",undefined,"command-library");
  const {showSection}=ctx;
  const tools=el("div",undefined,"phase-actions");
  ctx.tabs.append(tools);
  root.querySelector(".page-head").append(bar.actions);
  function jump(target) {
    if (!target) return;
    window.scrollBy({top:target.getBoundingClientRect().top-12});
    target.focus({preventScroll:true});
  }
  let toggle;
  tools.append(factoryMapToggle(root,ctx.btn,"task:"+project.id));
  if(!run) {
    toggle=ctx.btn("Шаблоны",()=>{
      editor.togglePresets();
    });
    toggle.prepend(icon("layers"));
    toggle.disabled=true;
    tools.append(toggle);
    toggle.setAttribute("aria-expanded","false");
  } else {
    tools.append(bar.edit);
    bar.bar.append(bar.presets);
  }
  if(runs.length) bar.bar.append(context);
  if(run && !ctx.demo) {
    const phone=ctx.btn("Телефон",async()=>{
      bar.bar.hidePopover();
      const {showPhoneAccess}=await import("./phone-access.js");
      await showPhoneAccess(ctx,run.run_id,phone);
    });
    phone.prepend(icon("smartphone"));
    bar.bar.append(phone);
  }
  library.tabIndex=-1;
  root.append(bar.bar,library,canvas);
  let editor,storyCommands=[],dispose;
  function inSection(section,commands) {
    return commands.map(cmd=>({...cmd,action:()=>{showSection(section);return cmd.action();}}));
  }
  ctx.setCommands(()=>[...inSection("graph",editor?.phaseCommands?.() || []),...inSection("log",storyCommands)]);
  if(run){
    const snapshot=await api("/runs/"+esc(run.run_id));
    if(!ctx.live()) return;
    bar.update(snapshot);
    const name=snapshot.config?.preset_name;
    if(name) bar.presets.textContent=({fast:"Fast Track",standard:"Standard SDD",deep:"Deep Engineering",review:"Только Review"})[name] || name;
    dispose=mountMonitor(canvas,{...ctx,task,jump,view:"command",projectId:project.id,run:snapshot,runs,toolsHost:tools,deliveryHost:bar.bar,
      onGraph:value=>{editor=value;ctx.setGraph(value);},
      onCommands:items=>{storyCommands=items;},
      onState:state=>{
        if(!ctx.live()) return;
        bar.update(state);
        if(run.run_id===runs[0]?.run_id) reflectRun(state);
      },
    });
  } else {
    const [config,tree]=await Promise.all([api(base+"/config"),
      ctx.fresh ? {accepted:[],draft:null} : api(base+"/hierarchy")]);
    if(!ctx.live()) return;
    const stories=draftHierarchy(ctx,ctx.view==="hierarchy",tree,(id,value)=>editor?.selectContextStory(id,value));
    const panes={log:el("div"),diff:el("div"),browser:el("div")};
    for(const [id,text] of [["log","События появятся после запуска задачи."],["diff","Рабочее дерево выделяется при запуске с фазой Build."],["browser","Здесь появятся действия браузера и снимки экрана во время запуска."]]){
      panes[id].append(el("p",ctx.demo ? {
        log:"Журнал исполнения доступен при запуске задачи локальным агентом.",
        diff:"Git diff доступен для рабочего дерева локального запуска.",
        browser:"Действия и снимки браузера доступны в локальном запуске.",
      }[id] : text,"muted"));
    }
    const params=new URLSearchParams(location.hash.slice(1)), initial=params.get("panel");
    let ready=false, diffLoaded=false;
    const inspector=commandInspector(panes,{initial,onSelect(id){
      saveSelection("panel",id);
      if(ready) showSection("log");
    }});
    canvas.className="draft-map"; canvas.tabIndex=0; canvas.dataset.commandZone="graph"; canvas.setAttribute("aria-label","Диаграмма фаз");
    const split=el("section",undefined,"mon-command-workspace preflight-workspace");
    ready=true;
    function openDiff() {
      if(ctx.section()==="log" && !panes.diff.hidden && !diffLoaded && !runs.length && task.worktree) {
        diffLoaded=true;
        explorer(panes.diff,ctx,task);
      }
    }
    ctx.onView(openDiff);
    const reports=runReports(ctx);
    if(runs.length) {
      const previous=el("div",undefined,"report-links");
      previous.append(el("small","Прошлые запуски"));
      for(const row of runs.slice(0,5)) {
        const date=new Date(row.created_at).toLocaleString("ru-RU");
        previous.append(ctx.btn(date+" · "+(statuses[row.status] || row.status),async()=>{
          await ctx.selectRun(row.run_id,"reports");
        }));
      }
      reports.section.append(previous);
    }
    split.append(stories.element,inspector.element); root.append(split,reports.section);
    openDiff();
    const setup=params.get("setup")==="1" && !runs.length;
    editor=mountGraph(canvas,{task,config,api,runs,projectId:project.id,demo:ctx.demo,onEditHierarchy:()=>{showSection("log");stories.openEditor();},
      onSelectStory:stories.select,
      libraryHost:library,completionHost:reports.completion,toolsHost:tools,
      onChoosing:open=>{
        toggle.setAttribute("aria-expanded",String(open));
        bar.editorReady(open);
        if(!open && setup && ctx.live()) {
          const query=new URLSearchParams(location.hash.slice(1));
          query.delete("setup");
          history.replaceState(history.state,"","#"+query);
        }
      },
      onSelectPhase:id=>saveSelection("phase",id)});
    if(params.has("phase")) editor.selectPhase(params.get("phase"),false);
    ctx.setGraph(editor);
    toggle.disabled=false;
    if(setup) editor.togglePresets(true);
    else bar.editorReady();
    // Catalog discovery can involve a provider process. The diagram needs only the task config.
    api("/models").then(models=>{if(ctx.live()) editor.updateModels(models);})
      .catch(e=>{if(ctx.live()) ctx.notice("Не удалось загрузить список моделей. "+e.message);});
    ctx.setCommands(()=>[...inSection("graph",editor.phaseCommands()),...inSection("graph",editor.presetCommands()),...inSection("log",stories.commands()),
      ...Object.entries(PANEL_NAMES).map(([id,label])=>({label:"Панель · "+label,action:()=>inspector.show(id)}))]);
    let pending=false;
    const watch=ctx.demo || runs.length?null:setInterval(async()=>{
      if(!ctx.live() || pending)return;
      pending=true;
      try{
        const [latest]=await api(base+"/runs");
        if(!latest || !ctx.live())return;
        clearInterval(watch);
        bar.found(latest);
        if(!document.querySelector("dialog[open]") && !editor.isEditing() &&
           !root.querySelector("input:focus,textarea:focus,[contenteditable=true]") && !useDraft && ctx.section()==="graph")
          await ctx.selectRun(latest.run_id,"graph");
      }catch(e){if(ctx.live())ctx.notice(e.message);}
      finally{pending=false;}
    },2200);
    dispose=()=>{clearInterval(watch);editor.destroy();stories.dispose();};
  }
  return dispose;
}
