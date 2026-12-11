import {mountGraph} from "./graph.js";
import {mountMonitor,commandInspector,explorer} from "./monitor.js";
import {icon} from "./shell.js";

const esc=encodeURIComponent;
const statuses={running:"В работе",waiting:"Ожидает решения",done:"Завершён",failed:"Ошибка",stopped:"Остановлен"};
const count=new Intl.NumberFormat("ru-RU");

function telemetry(ctx,runId,hasActiveRun) {
  const {el,btn,api,task}=ctx;
  const bar=el("section",undefined,"telemetry command-telemetry");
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
  const right=el("div",undefined,"metric-actions"), presets=el("div",undefined,"command-preset");
  const actions=el("div",undefined,"run-actions");
  right.append(presets,actions); bar.append(right);
  let state=null,loading=false,metricsRevision,requesting=false;
  async function refresh() {
    if(loading) return;
    loading=true;
    try {
      const query=new URLSearchParams(runId?{run_id:runId}:{task_id:task.id});
      const {total}=await api("/analytics?"+query);
      function tokenCount(n,unknown) { return count.format(n)+(unknown?" + ?":""); }
      tokens.replaceChildren(tokenCount(total.input_tokens,total.unknown_input_calls), el("em"," / "),
        tokenCount(total.output_tokens,total.unknown_output_calls));
      const knownTokens=total.input_tokens+total.output_tokens;
      tokenShare.hidden=Boolean(total.unknown_input_calls || total.unknown_output_calls);
      tokenShare.value=knownTokens ? total.input_tokens/knownTokens : 0;
      tokens.title="Вызовы агентов: "+count.format(total.calls);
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
  pause.title="Приостановить на границе фаз"; stop.title="Завершить запуск на границе фаз";
  const indicator=el("span",undefined,"run-indicator");
  const prepare=btn("Настроить следующий запуск",()=>ctx.selectRun("draft"));
  if(runId) actions.append(indicator,pause,stop,prepare);
  else {
    const launch=btn("Запустить задачу",ctx.launch,"primary"); launch.prepend(icon("play"));
    launch.disabled=hasActiveRun; actions.append(launch);
    if(hasActiveRun) actions.append(btn("К текущему запуску",()=>ctx.selectRun("")));
  }
  function update(next) {
    state=next;
    const active=["running","waiting"].includes(state.status);
    const supported=Object.hasOwn(state,"pending_control");
    pause.hidden=state.status!=="running" || !supported;
    stop.hidden=!active || !supported;
    const delivering=state.phase==="complete" && state.status==="running";
    pause.disabled=requesting || Boolean(state.pending_control) || delivering;
    stop.disabled=requesting || state.pending_control==="stop" || delivering;
    prepare.hidden=active;
    indicator.dataset.state=state.status;
    indicator.textContent=state.pending_control==="stop"?"Остановка после фазы":state.pending_control==="pause"?"Пауза после фазы":statuses[state.status] || state.status;
    trees.textContent=String(state.worktree_count ?? Number(active && Boolean(state.base_sha)));
    trees.title=state.git_branch || "";
    const end=active?Date.now():Date.parse(state.updated_at);
    const secs=Math.max(0,Math.floor((end-Date.parse(state.created_at))/1000));
    elapsed.textContent=Number.isFinite(secs)?[Math.floor(secs/3600),Math.floor(secs/60)%60,secs%60].map(n=>String(n).padStart(2,"0")).join(":"):"—";
    if(!loading && metricsRevision!==state.revision) { metricsRevision=state.revision; refresh(); }
  }
  if(!runId) refresh();
  return {bar,presets,update};
}

function draftHierarchy(ctx,initialEdit,initialTree) {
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
        row.name="current-story"; row.open=selected===story.id;
        function selectStory(){
          selected=story.id; saveSelection("story",selected);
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
  return {element,commands:()=>commands,dispose:()=>release?.(),openEditor:()=>{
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
  const {el,api,project,task}=ctx, base="/tasks/"+esc(task.id);
  const runs=await api(base+"/runs");
  if(!ctx.live()) return;
  const useDraft=ctx.runId==="draft" || ctx.view==="hierarchy";
  const run=useDraft?null:runs.find(item=>item.run_id===ctx.runId) ?? runs[0];
  const bar=telemetry(ctx,run?.run_id,runs.some(r=>["running","waiting"].includes(r.status)));
  const context=el("div",undefined,"run-context");
  if(runs.length){
    const options=[["draft","Настройка следующего запуска"],...runs.map(r=>[r.run_id,
      [new Date(r.created_at).toLocaleString("ru-RU"),statuses[r.status] || r.status,r.run_id.slice(0,8)].join(" · ")])];
    const picker=ctx.field("История запусков","select",{items:options,value:run?.run_id || "draft"});
    picker.input.onchange=()=>ctx.selectRun(picker.input.value).catch(e=>{picker.input.value=run?.run_id || "draft";ctx.notice(e.message);});
    context.append(picker.wrap);
  }
  const canvas=el("div"); root.append(context,bar.bar,canvas);
  const hint=document.querySelector(".key-hint"); hint.hidden=false;
  let editor,storyCommands=[],dispose;
  ctx.setCommands(()=>[...(editor?.phaseCommands?.() || []),...(editor?.presetCommands?.() || []),...storyCommands]);
  if(run){
    const snapshot=await api("/runs/"+esc(run.run_id));
    if(!ctx.live()) return;
    bar.update(snapshot);
    const name=snapshot.config?.preset_name;
    if(name) bar.presets.textContent=({fast:"Fast Track",standard:"Standard SDD",deep:"Deep Engineering"})[name] || name;
    dispose=mountMonitor(canvas,{...ctx,view:"command",projectId:project.id,run:snapshot,
      onGraph:value=>{editor=value;ctx.setGraph(value);},
      onCommands:items=>{storyCommands=items;},
      onState:state=>{if(ctx.live()) bar.update(state);},
    });
  } else {
    const [config,models,tree]=await Promise.all([api(base+"/config"),api("/models"),api(base+"/hierarchy")]);
    if(!ctx.live()) return;
    const stories=draftHierarchy(ctx,ctx.view==="hierarchy",tree);
    const panes={config:el("div"),log:el("div"),diff:el("div"),browser:el("div")};
    for(const [id,text] of [["log","События появятся после запуска задачи."],["diff","Рабочее дерево выделяется при запуске с фазой Build."],["browser","Здесь появятся действия браузера и снимки экрана во время запуска."]]){
      panes[id].append(el("p",ctx.demo ? {
        log:"Журнал исполнения доступен при запуске задачи локальным агентом.",
        diff:"Git diff доступен для рабочего дерева локального запуска.",
        browser:"Действия и снимки браузера доступны в локальном запуске.",
      }[id] : text,"muted"));
    }
    const params=new URLSearchParams(location.hash.slice(1)), initial=params.get("panel");
    const inspector=commandInspector(panes,{initial:Object.hasOwn(panes,initial)?initial:"config",onSelect(id){
      saveSelection("panel",id);
      if(id==="diff" && !runs.length && task.worktree) explorer(panes.diff,ctx,task);
    }});
    canvas.tabIndex=0; canvas.dataset.commandZone="graph"; canvas.setAttribute("aria-label","Диаграмма фаз");
    const split=el("section",undefined,"mon-command-workspace preflight-workspace");
    split.append(stories.element,inspector.element); root.append(split);
    editor=mountGraph(canvas,{task,config,api,projectId:project.id,models,demo:ctx.demo,onEditHierarchy:stories.openEditor,
      inspectorHost:panes.config,presetHost:bar.presets,onInspect:id=>{
      saveSelection("phase",id); inspector.show("config");
    }});
    if(params.has("phase")) editor.selectPhase(params.get("phase"),false);
    ctx.setGraph(editor);
    ctx.setCommands(()=>[...editor.phaseCommands(),...editor.presetCommands(),...stories.commands(),
      ...Object.keys(panes).map(id=>({label:"Панель · "+({log:"Live Log",diff:"Diff",browser:"Browser",config:"Phase Config"})[id],action:()=>inspector.show(id)}))]);
    dispose=()=>{editor.destroy();stories.dispose();};
  }
  return ()=>{dispose?.();hint.hidden=true;};
}
