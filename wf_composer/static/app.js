import {setupDesktop,projectTree,taskSearch,closeDrawer,desktopTabs} from "./desktop.js";
import {phaseNames,roleNames} from "./transition-plan.js";
import {factoryPrompt} from "./default-prompts.js";
import {icon, setupCommands, setupTheme, setupShortcuts, trackDraft, trackFields, hasDraft, confirmDiscard} from "./shell.js";
import {showConnections} from "./connections.js";

const $ = id => document.getElementById(id);
const esc = encodeURIComponent;
const hostedDemo = document.documentElement.hasAttribute("data-composer-demo");
const demo = hostedDemo || new URLSearchParams(location.search).get("demo") === "1";
let api = localApi;
let token, projects = [], current, graph, cleanup, generation = 0;
const nav = {tasks:"Задачи",analytics:"Аналитика",settings:"Настройки проекта"};
const taskViews = new Set(["graph","hierarchy","monitor"]);
const navIcons = {tasks:"layout-grid",analytics:"chart-no-axes-column",settings:"settings-2"};
const recentTasks = new Map();
const overviewHashes = new Map();
let taskCommands = () => [];
let releaseTool;
const phases = {enrich:"Enrich",architect:"Architect",plan:"Plan",test_first:"Test-First",build:"Build",verify:"Verify",review:"Review",approve:"Approve"};

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function btn(text, action, cls) {
  const b = el("button", text, cls);
  b.type = "button";
  b.addEventListener("click", async () => {
    b.disabled = true;
    try { await action(); } catch (e) { notice(e.message); }
    finally { b.disabled = false; }
  });
  return b;
}
function notice(msg) { $("notice").textContent=msg; $("notice").hidden=!msg; }
async function localApi(path, body) {
  const init = body === undefined ? {} : {method:"POST",headers:{"Content-Type":"application/json","X-WF-Token":token},body:JSON.stringify(body)};
  const res = await fetch("/api"+path,{cache:"no-store",...init});
  const data = await res.json();
  if (!res.ok) throw Object.assign(new Error(data.error || "Ошибка сервера"),{code:data.code,status:res.status});
  return data;
}
function head(root,title,desc,action) {
  const row=el("div",undefined,"page-head"), group=el("div");
  group.append(el("h1",title)); if(desc) group.append(el("p",desc));
  row.append(group); if(action) row.append(action); root.append(row);
}
function empty(root,title,desc,action) {
  const box=el("section",undefined,"empty");
  box.append(el("h2",title),el("p",desc)); if(action) box.append(action); root.append(box);
}
function field(name,type="text", options={}) {
  const wrap=el("label",undefined,"field"); wrap.append(el("span",name));
  const tag=type==="textarea" || type==="select" ? type : "input";
  const input=el(tag); input.setAttribute("aria-label",name); if(tag==="input") input.type=type;
  for (const [v,label] of options.items || []) input.add(new Option(label,v));
  if(options.value!==undefined) input.value=options.value;
  input.required=!!options.required;
  if(options.placeholder) input.placeholder=options.placeholder;
  wrap.append(input); if(options.hint) wrap.append(el("small",options.hint));
  return {wrap,input};
}
function dialog(title,fields,submitLabel,onSubmit) {
  const d=$("dialog"), f=$("dialog-form");
  $("dialog-title").textContent=title; d.setAttribute("aria-labelledby","dialog-title");
  $("dialog-error").textContent=""; $("submit").textContent=submitLabel;
  $("fields").replaceChildren(...fields); $("submit").disabled=false; $("cancel").disabled=false;
  trackFields(f);
  protectClose(d, $("cancel"), () => $("submit").disabled);
  f.onsubmit=async e=>{
    e.preventDefault(); if($("submit").disabled) return;
    $("submit").disabled=true; $("cancel").disabled=true;
    try {
      const after=await onSubmit();
      if(after===false) return;
      d.close();
      if(after) await after();
    }
    catch(err){ if(d.open) $("dialog-error").textContent=err.message; else notice(err.message); }
    finally { $("submit").disabled=false; $("cancel").disabled=false; }
  };
  d.showModal();
}
function protectClose(panel, button, busy = () => false) {
  async function close() {
    if (busy()) return;
    if (!hasDraft(panel) || await confirmDiscard(panel)) panel.close();
  }
  button.onclick = close;
  panel.oncancel = event => {
    if (event.target !== panel) return;
    event.preventDefault();
    close();
  };
}
document.querySelector(".skip").onclick=e=>{
  e.preventDefault();
  $("main").focus();
};
function projectDialog(){
  if(demo) {
    notice("Папки проектов открываются в локальной сессии. В демо доступны Atlas Platform и Orbit Console.");
    return;
  }
  const path=field("Папка проекта","text",{hint:"Если папки ещё нет, Composer создаст её."});
  const manual=el("details",undefined,"folder-manual");
  manual.append(el("summary","Ввести путь вручную"),path.wrap);
  const title=el("strong"), subtitle=el("small");
  const text=el("span",undefined,"folder-copy");
  text.append(title,subtitle);
  function showSelection() {
    const value=path.input.value.trim();
    title.textContent=value ? value.replaceAll("\\","/").split("/").filter(Boolean).pop() || value : "Выбрать папку";
    subtitle.textContent=value || "Открыть системный проводник";
    browse.dataset.selected=String(Boolean(value));
    browse.setAttribute("aria-label",value ? "Изменить папку: "+value : "Выбрать папку");
  }
  const browse=btn("",async()=>{
    $("dialog-error").textContent="";
    try {
      const selected=await api("/project-folder",{});
      if (selected.path) {
        path.input.value=selected.path;
        manual.open=false;
        showSelection();
      }
    } catch (error) {
      if (browse.isConnected) $("dialog-error").textContent=error.message;
    }
  },"folder-picker");
  const folderIcon=icon("folder-open");
  folderIcon.classList.add("folder-icon");
  browse.append(folderIcon,text);
  path.input.addEventListener("input",showSelection);
  showSelection();
  dialog("Открыть или создать проект",[browse,manual],"Открыть",async()=>{
    if (!path.input.value.trim()) {
      browse.focus();
      throw new Error("Выберите папку проекта или введите путь вручную.");
    }
    const timeZone=Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
    const p=await api("/projects",{path:path.input.value.trim(),timezone:timeZone});
    return async()=>{projects=await api("/projects"); await go(p.id,"tasks");
      if(p.needs_git_init) gitDialog(p);};
  });
}
function gitDialog(p){
  dialog("Инициализировать Git?",[el("p","Без Git можно создавать задачи, настраивать фазы и проводить ревью проекта. Для Build понадобится отдельное рабочее дерево.")],"Инициализировать",async()=>{
    await api("/projects/"+esc(p.id)+"/git",{}); return ()=>notice("Git инициализирован.");
  });
}
$("open-project").onclick=projectDialog;
function createDialog(p, factory=false) {
  const title=field("Название","text",{required:true});
  const description=field("Описание","textarea");
  const kind=el("div",null,"create-kind");
  kind.setAttribute("role","group");
  kind.setAttribute("aria-label","Что создать");
  const taskButton=btn("Задача",()=>select(false));
  const factoryButton=btn("Фабрика",()=>select(true));
  taskButton.prepend(icon("square-pen"));
  factoryButton.prepend(icon("activity"));
  kind.append(taskButton,factoryButton);
  const hint=el("p",null,"create-hint");
  const exists=p.factory_enabled!==undefined;
  function select(isFactory) {
    if($("submit").disabled) return;
    factory=isFactory;
    const existing=factory && exists;
    taskButton.setAttribute("aria-pressed",String(!factory));
    factoryButton.setAttribute("aria-pressed",String(factory));
    $("dialog-title").textContent=existing?"Фабрика проекта":factory?"Новая фабрика":"Новая задача";
    $("submit").textContent=existing?"Открыть фабрику":factory?"Создать фабрику":"Создать задачу";
    $("dialog-error").textContent="";
    title.wrap.hidden=description.wrap.hidden=existing;
    title.input.disabled=description.input.disabled=existing;
    title.input.placeholder=factory?"Например, проверка документов OCR":"Название задачи";
    description.input.placeholder=factory?"Какие задачи должна обрабатывать фабрика?":"Какой результат должен получить пользователь?";
    hint.hidden=!factory;
    hint.textContent=existing?"В проекте уже есть фабрика «"+(p.factory_name || "Фабрика")+"». Для каждого проекта доступна одна фабрика.":
      "Настройте уведомления или периодические проверки в Intake. Приём начнётся по кнопке «Запуск».";
  }
  dialog("",[kind,title.wrap,description.wrap,hint],"",async()=>{
    if(factory && exists) {
      if(hasDraft($("dialog")) && !await confirmDiscard($("dialog"))) return false;
      return ()=>factoryBoard(p);
    }
    const name=title.input.value.trim(), details=description.input.value.trim();
    if(!name) throw new Error(factory?"Введите название фабрики.":"Введите название задачи.");
    const path="/projects/"+esc(p.id);
    if(factory) {
      const result=await api(path+"/factory",{create_only:true,options:{
        name,description:details,phase_enabled:true,enabled:false,notifications:true,source:"project",
        intake:"single",parallel:1,mode:"launch"
      }});
      p.factory_enabled=result.options.phase_enabled;
      p.factory_name=result.options.name;
      return ()=>go(p.id,"factory");
    }
    const prompt=[name,details].filter(Boolean).join("\n\n");
    const task=await api(path+"/tasks",{prompt});
    return ()=>go(p.id,"graph",task.id,"",{setup:"1"},task);
  });
  select(factory);
  if(!title.input.disabled) title.input.focus();
}
function hashFor(p,view,t="",r="") {
  return new URLSearchParams(Object.entries({p,v:view,t,r}).filter(([,v])=>v)).toString();
}
async function go(p,view,t="",r="",options={},createdTask=null) {
  if (hasDraft() && !await confirmDiscard(document.body)) return;
  if(graph) await graph.flush();
  const before=new URLSearchParams(location.hash.slice(1));
  if(before.get("v")==="tasks" && before.get("p")) overviewHashes.set(before.get("p"),before.toString());
  closeDrawer();
  const target=new URLSearchParams(hashFor(p,view,t,r));
  if(view==="tasks" && t) {
    const previous=new URLSearchParams(overviewHashes.get(p));
    target.set("group",previous.get("group") || before.get("group") || "status");
  }
  for(const [key,value] of Object.entries(options)) target.set(key,value);
  const hash=view==="tasks" && !t && overviewHashes.has(p) ? overviewHashes.get(p) : target.toString();
  if(location.hash.slice(1)!==hash) {
    const state=taskViews.has(view) && overviewHashes.has(p) ? {overview:overviewHashes.get(p)} : null;
    history.pushState(state,"","#"+hash);
  }
  window.scrollTo(0,0);
  await render(createdTask);
}
async function openFactory(p,{step=null,tools=false}={}) {
  const params=new URLSearchParams(location.hash.slice(1));
  const owner=params.get("p")===p.id ? graph : null;
  await owner?.flush();
  const {showFactory}=await import("./factory.js");
  await showFactory({project:p,api,demo,el,field,step,tools,graph:owner});
}
function factoryBoard(p) {
  return p.factory_enabled===undefined ? createDialog(p,true) : go(p.id,"factory");
}
function factoryTools(project) { return openFactory(project,{tools:true}); }
function sidebar(p, view, tid) {
  const commands=[{label:"Открыть или создать проект",action:projectDialog}];
  function projectLinks(project,menu) {
    const current=project.id===p?.id;
    section(menu,nav.tasks,navIcons.tasks,()=>go(project.id,"tasks"),current && view==="tasks",current);
    section(menu,"Командный центр","layers",async()=>{
      const last=recentTasks.get(project.id) ?? (await api("/projects/"+esc(project.id)+"/tasks")).at(-1)?.id;
      await go(project.id,last?"graph":"tasks",last);
    },current && taskViews.has(view) && !!tid,current);
  }
  const slot=projectTree(projects,p,view==="tasks" || (!tid && taskViews.has(view)),tid,{
    el,btn,api,go,projectLinks,create:createDialog,factoryBoard,factoryTools,board:view==="factory",
  });
  const settingsShortcut=$("compact-settings");
  settingsShortcut.hidden=!p;
  settingsShortcut.replaceChildren(icon("settings-2"));
  settingsShortcut.onclick=()=>document.querySelector('#nav [aria-label="Настройки проекта"]')?.click();
  const rail=$("nav");
  rail.replaceChildren();
  function section(group, label, glyph, action, active, register=true) {
    const button=btn("",action,"side-link");
    button.title=label; button.setAttribute("aria-label",label);
    if(active) button.setAttribute("aria-current","page");
    button.append(icon(glyph),label);
    if(active) button.append(icon("check"));
    group.append(button);
    if(register) commands.push({label,action});
  }
  if(p){
    for(const key of ["settings","analytics"]) {
      const overlay=view==="factory" || tid && taskViews.has(view);
      section(rail,nav[key],navIcons[key],overlay?()=>projectTool(p,key):()=>go(p.id,key),view===key);
    }
    commands.push({label:p.factory_enabled===undefined?"Создать фабрику":"Открыть фабрику",action:()=>factoryBoard(p)});
    commands.push({label:"Новая задача",action:()=>createDialog(p)});
  }
  commands.push({label:"Горячие клавиши",action:()=>$("open-help").click()});
  commands.push({label:"Модели",action:()=>$("open-connections").click()});
  commands.push({label:"Сменить тему",action:()=>$("theme").click()});
  updateCommands(()=>[...commands,...taskCommands(),...taskSearch(projects,go)]);
  return slot;
}
setupDesktop();
const updateCommands=setupCommands(notice);
setupTheme();
setupShortcuts();
protectClose($("project-tool"), $("close-project-tool"));
$("project-tool").addEventListener("close",()=>{
  releaseTool?.(); releaseTool=null; $("project-tool-body").replaceChildren();
});
async function projectTool(project,view,taskId){
  if(graph) await graph.flush();
  const panel=$("project-tool"), body=el("div");
  $("project-tool-body").replaceChildren(body);
  panel.setAttribute("aria-label",nav[view]); panel.showModal();
  try {
    if(view==="settings") await settingsView(body,project);
    else {
      head(body,nav[view],project.name);
      const {mountMonitor}=await import("./monitor.js");
      if(!body.isConnected || !panel.open) return;
      const host=el("div"); body.append(host);
      releaseTool=mountMonitor(host,{api,projectId:project.id,view,taskId});
    }
  } catch(error){body.append(el("p",error.message));}
}
async function render(createdTask=null) {
  const id=++generation;
  if(graph) {try{await graph.flush();}catch(e){if(current) history.replaceState(null,"","#"+current); notice(e.message); return;}}
  if(id!==generation) return;
  if($("project-tool").open) $("project-tool").close();
  if(typeof cleanup==="function") cleanup(); cleanup=null; graph=null; taskCommands=()=>[];
  notice(""); const params=new URLSearchParams(location.hash.slice(1));
  const p=projects.find(x=>x.id===params.get("p")) || projects[0];
  const requested=params.get("v");
  const newFactory=requested==="factory" && p && p.factory_enabled===undefined;
  const view=requested==="board" || newFactory ? "tasks" : requested || "tasks", tid=params.get("t");
  const rid=params.get("r");
  if(p && taskViews.has(view) && history.state?.overview) overviewHashes.set(p.id,history.state.overview);
  current=hashFor(p?.id,view,tid,rid);
  const slot=sidebar(p,view,tid), root=el("div");
  $("content").replaceChildren(root);
  let pending;
  try{
    if(!p) {
      const welcome=el("section",undefined,"welcome"),intro=el("div");
      intro.append(el("h1","Рабочее пространство"),
        el("p","Откройте папку проекта, чтобы создать задачу и настроить её фазы."));
      const open=btn("Открыть проект",projectDialog,"primary welcome-actions"); open.prepend(icon("folder-open"));
      welcome.append(intro,open); root.append(welcome);
      const [{mountGraph},presets]=await Promise.all([import("./graph.js"),api("/presets")]);
      if(id!==generation) return;
      const canvas=el("section"); root.append(canvas);
      graph=mountGraph(canvas,{config:presets.standard,api,preview:true});
      cleanup=graph.destroy;
      return;
    }
    if(view==="factory") {
      const {mountFactoryBoard}=await import("./factory-board.js");
      if(id!==generation) return;
      const release=await mountFactoryBoard(root,{el,btn,api,project:p,go,demo,drawSidebar:slot,
        openFactory:step=>openFactory(p,{step}),setGraph:g=>{if(id===generation) graph=g;}});
      if(id===generation) cleanup=release; else release();
      return;
    }
    if(view==="settings"){ await settingsView(root,p); return; }
    if(view==="tasks" || (!tid && taskViews.has(view))) {
      const release=await taskList(root,p,slot);
      if(id===generation) {
        cleanup=release;
        if(newFactory || (params.get("factory")==="1" && params.get("p")===p.id)) {
          history.replaceState(history.state,"","#"+current);
          return factoryBoard(p);
        }
      } else release();
      return;
    }
    if(view==="analytics"){
      head(root,nav[view],p.name);
      const {mountMonitor}=await import("./monitor.js");
      if(id!==generation) return;
      const body=el("div"); root.append(body);
      const release=mountMonitor(body,{api,projectId:p.id,view});
      if(id===generation) cleanup=release; else if(typeof release==="function") release(); return;
    }
    const fresh=createdTask?.id===tid;
    const task=fresh ? createdTask : await api("/tasks/"+esc(tid));
    if(id!==generation) return;
    if(task.project_id!==p.id) throw new Error("Задача относится к другому проекту.");
    recentTasks.set(p.id,task.id);
    const taskKey=el("div",task.id,"task-id sr-only");
    root.append(taskKey);
    const firstLine=task.prompt.split("\n")[0];
    head(root, firstLine.length>100?firstLine.slice(0,100)+"…":firstLine);
    if(task.prompt!==firstLine || firstLine.length>100){
      const details=el("details");details.append(el("summary","Постановка задачи"),el("p",task.prompt));root.append(details);
    }
    const previousTask=new URLSearchParams(overviewHashes.get(p.id)).get("t");
    const legacyLog=params.get("focus")==="log" || (!params.has("focus") && ["log","browser","diff"].includes(params.get("panel")));
    const initial=params.get("section") || (view==="hierarchy" || legacyLog ? "log" : "graph");
    let onView;
    function selectSection(section) {
      if(id!==generation || !root.isConnected) return;
      const previous=root.dataset.section;
      root.dataset.section=section;
      for(const tab of tabs.querySelectorAll("[data-view]")) {
        if(tab.dataset.view===section) tab.setAttribute("aria-current","page");
        else tab.removeAttribute("aria-current");
      }
      const query=new URLSearchParams(location.hash.slice(1));
      query.set("section",section);
      if(previous && previous!==section) {
        query.delete("focus");
        window.scrollTo(0,0);
      }
      history.replaceState(history.state,"","#"+query);
      onView?.();
    }
    const tabs=desktopTabs({el,btn,
      board:()=>go(p.id,"tasks",previousTask===tid?"":tid),
      graph:()=>selectSection("graph"),
      ledger:task.factory_version!=null?()=>go(p.id,"factory","","",{section:"journal",fj_task:tid,
        ...(params.get("r")?{fj_run:params.get("r")}:{})}):null,
      journal:()=>selectSection("log"),
      reports:()=>selectSection("reports"),
    },initial);
    root.append(tabs);
    selectSection(["log","reports"].includes(initial) ? initial : "graph");
    pending=el("p","Загружаем задачу…","muted");
    pending.setAttribute("role","status");
    root.append(pending);
    const {mountCommandCenter}=await import("./command-center.js");
    if(id!==generation) return;
    const release=await mountCommandCenter(root,{
      project:p,task,view,runId:rid,api,el,btn,field,notice,demo,tabs,fresh,
      showSection:selectSection,section:()=>root.dataset.section,onView:fn=>{onView=fn;},
      live:()=>id===generation && root.isConnected,
      openTask:id=>go(p.id,"graph",id),
      selectRun:(run,section="graph")=>go(p.id,"graph",tid,run,{section}),
      launch:()=>launchDialog(p,task),
      taskUsage:()=>projectTool(p,"analytics",task.id),
      setGraph:editor=>{if(id===generation) graph=editor;},
      setCommands:commands=>{if(id===generation) taskCommands=commands;},
    });
    pending.remove();
    if(id===generation) {
      cleanup=release;
      if(root.dataset.section==="graph" && params.get("focus")==="phase" && graph && !root.querySelector(".mon-graph")) graph.selectPhase(params.get("phase"));
    } else release?.();
  }catch(e){if(id===generation){pending?.remove(); notice(e.message); root.append(btn("Повторить загрузку",render));}}
}
async function taskList(root,p,slot){
  const {mountProjectWorkspace}=await import("./project-workspace.js");
  if(!location.hash && root.isConnected) history.replaceState(null,"","#"+hashFor(p.id,"tasks"));
  return mountProjectWorkspace(root,p,{el,btn,api,dialog,field,slot,demo,
    openFactoryBoard:()=>factoryBoard(p),openFactoryTools:()=>factoryTools(p),
    openTask:(task,view,options)=>go(p.id,view,task.id,"",options),
    onSelect:task=>{
      if(task) recentTasks.set(p.id,task.id);
    },
    createTask:()=>createDialog(p)});
}
async function launchDialog(p,t){
  if(demo) {
    notice("Запуск агентов и создание рабочего дерева Git доступны в локальной сессии с вашим проектом.");
    return;
  }
  const editor=graph;
  await editor.flush();
  const {phases,completion}=editor.getConfig();
  const usesBuild=phases.build.enabled;
  const git=usesBuild?await api("/projects/"+esc(p.id)+"/branches"):{};
  const branch=field("Базовая ветка","select",{items:(git.branches||[]).map(b=>[b,b]),value:git.branch});
  const nodes=usesBuild&&git.branches?.length?[branch.wrap]:[];
  let roles=[];
  try {
    roles=await api("/tasks/"+esc(t.id)+"/launch-roles",{config:editor.getConfig()});
  } catch(error) {
    if(error.status!==404) throw error;
    nodes.push(el("p","Обновите локальный сервер Composer для просмотра моделей перед запуском."));
  }
  if(roles.length) {
    const runtimes=[...new Set(roles.map(r=>r.runtime))];
    const section=el("details"), list=el("div",null,"stack");
    section.open=runtimes.length>1;
    section.append(el("summary","Агенты · "+runtimes.join(" + ")),list);
    if(section.open) list.append(el("strong","В этом запуске используются разные адаптеры."));
    for(const r of roles){
      const name=(r.kind==="gate"?"Проверка фазы · ":"")+(Object.hasOwn(roleNames,r.role)?roleNames[r.role]:r.role);
      const row=el("div");
      row.append(el("strong",phaseNames[r.phase]+" · "+name),el("div",
        [r.runtime,r.model || "Модель по умолчанию",r.thinking ? r.thinking+(r.auto?" (авто)":"") : "Авто",r.inherited && "модель унаследована"].filter(Boolean).join(" · ")));
      list.append(row);
    }
    list.append(el("small","Для автоматических параметров показаны доступные настройки адаптера. Фактические значения можно сверить в журнале."));
    nodes.push(section);
  }
  if(phases.review.enabled){
    const s=phases.review.settings;
    const adaptive=s.adaptive_rounds && usesBuild && phases.verify.enabled && s.clean_runs_required>1;
    nodes.push(el("p","Review · чистых раундов подряд "+(adaptive?"1 или "+s.clean_runs_required+" в зависимости от риска":s.clean_runs_required)));
  }
  const briefingOptions={};
  if(phases.enrich.enabled && phases.enrich.settings.briefing && phases.enrich.settings.respondent==="ai_panel"){
    const details=el("details"), group=el("div",null,"stack");
    details.append(el("summary","Брифинг · вопросы и раунды"),group);
    if(phases.enrich.settings.depth==="adaptive") group.append(el("p","Авто · один вызов на поиск существенных вопросов. Если вопросов нет, группа экспертов не запускается."));
    group.append(el("p","Обычно 5 вызовов на первый раунд · вопросы, три эксперта и общая сводка. Уточнения и длинные ответы потребуют дополнительных вызовов. Новый раунд только по согласованию."));
    for(const [key,label,value,max] of [["questions","Вопросов в раунде",24,100],["rounds","Максимум раундов",3,10]]){
      const f=field(label,"number",{value});
      f.input.type="number";f.input.min="1";f.input.max=String(max);f.input.value=String(value);
      group.append(f.wrap);briefingOptions[key]=f.input;
    }
    nodes.push(details);
  }
  const merge=field("Слить изменения в базовую ветку после автокоммита","checkbox");
  if(usesBuild && completion.auto_commit) nodes.push(merge.wrap);
  const init=usesBuild&&!git.initialized, first=usesBuild&&!git.head;
  if(init) nodes.push(el("p","Для отдельного рабочего дерева потребуется инициализировать Git."));
  const selected=[];
  let initialFiles=false;
  if(first){
    const files=await api("/projects/"+esc(p.id)+"/initial-files");
    initialFiles=!!(files.files.length || files.excluded.length);
    if(initialFiles){
      nodes.push(el("p","Выберите исходные файлы первого локального коммита. Остальные файлы останутся только в основной папке."));
      for(const name of files.files){
        const f=field(name,"checkbox");
        selected.push([name,f.input]);nodes.push(f.wrap);
      }
      if(files.excluded.length)nodes.push(el("small","Исключены · "+files.excluded.join(", ")));
    }else nodes.push(el("p","В пустом проекте будет создан начальный коммит."));
  }
  if(!usesBuild) {
    nodes.push(el("p",phases.review.enabled
      ? "Review проверит текущие файлы проекта. Замечания сохранятся в отчёте без автоматических исправлений."
      : "Задача запустится с сохранёнными настройками фаз без Build."));
    if(phases.test_first.enabled) nodes.push(el("p","Test-First использует отдельную рабочую копию при наличии коммита Git. Без него запись в проект выполняется по одной задаче."));
  }
  dialog("Запуск задачи",nodes,init?"Инициализировать Git и запустить":first?"Создать коммит и запустить":"Запустить",async()=>{
    await editor.flush();
    if(initialFiles)await api("/projects/"+esc(p.id)+"/initial-files",{paths:selected.filter(([,input])=>input.checked).map(([name])=>name)});
    let res;
    try{res=await api("/tasks/"+esc(t.id)+"/runs",{config:editor.getConfig(),brief_policy:Object.fromEntries(Object.entries(briefingOptions).map(([k,input])=>[k,Number(input.value)])),base_branch:branch.input.value||null,merge:merge.input.checked,init_git:init,allow_empty_commit:first && !initialFiles});}
    catch(e){
      if(e.status!==409)throw e;
      res=(await api("/tasks/"+esc(t.id)+"/runs")).find(r=>["running","waiting"].includes(r.status));
      if(!res)throw e;
    }
    return ()=>go(p.id,"graph",t.id,res.run_id);
  });
}

async function settingsView(root,p){
  head(root,"Настройки проекта",p.name);
  const grid=el("div",undefined,"settings-grid");root.append(grid);
  const tools=el("section",undefined,"panel"),prompts=el("section",undefined,"panel");
  grid.append(tools,prompts); tools.append(el("h2","Команды проверок"));
  const commands=el("div",undefined,"stack"); tools.append(commands);
  const prefix="/projects/"+esc(p.id);
  const purposes={test:"Тесты",lint:"Линтер",mutation:"Мутационные тесты",sast:"Статический анализ безопасности",dast:"Проверка безопасности приложения",coverage:"Покрытие",complexity:"Метрики сложности",cfg:"Граф потока управления"};
  function editCommand(row={}){
    const lang=field("Язык","text",{required:true,value:row.language||"",placeholder:"python"});
    const purpose=field("Назначение","select",{items:Object.entries(purposes),value:row.purpose||"test"});
    const args=field("Команда и аргументы","textarea",{required:true,value:(row.argv||[]).join("\n"),hint:"По одному аргументу на строку. Первая строка — исполняемый файл.",placeholder:"python\n-m\nunittest"});
    const explainPurpose=()=>{
      const passive=purpose.input.value==="dast";
      args.wrap.querySelector("small").textContent=passive?
        "Первая строка — passive-har, вторая — путь к записанному HAR внутри рабочего дерева.":
        "По одному аргументу на строку. Первая строка — исполняемый файл.";
      args.input.placeholder=passive?"passive-har\n.wf-composer/observations/app.har":"python\n-m\nunittest";
    };
    purpose.input.onchange=explainPurpose;explainPurpose();
    dialog("Команда проверки",[lang.wrap,purpose.wrap,args.wrap],"Сохранить команду",async()=>{
      await api(prefix+"/commands",{language:lang.input.value.trim(),purpose:purpose.input.value,argv:args.input.value.replaceAll("\r","").split("\n")});
      return refreshCommands;
    });
  }
  async function refreshCommands(){
    const rows=await api(prefix+"/commands"+(demo?"":"?detect=1"));
    commands.replaceChildren();
    if(!rows.length) commands.append(el("p",demo ? "Автоподбор по файлам доступен в локальном проекте." :
      "Если команда неизвестна, Verify запросит предложение у модели и покажет его для подтверждения.","muted"));
    for(const row of rows){
      const label=row.language+" · "+(purposes[row.purpose]||row.purpose);
      const card=row.detected ? el("div",undefined,"item auto-check") : btn("",()=>editCommand(row),"item");
      card.append(el("small",label+(row.detected?" · Авто":" · Сохранено")),
        el("code",row.argv.map(arg=>[...arg].some(c=>!c.trim())?JSON.stringify(arg):arg).join(" ")));
      if(row.detected) card.append(el("small",(row.cwd==="."?"":row.cwd+" · ")+row.detected+
        (row.script_revision?" · потребуется подтверждение":"")));
      commands.append(card);
      if(!demo && !row.detected && ["test","lint"].includes(row.purpose)){
        commands.append(btn("Вернуть автоподбор · "+purposes[row.purpose]+" · "+row.language,()=>dialog("Вернуть автоподбор?",
          [el("p","Сохранённая команда «"+row.argv.join(" ")+"» будет удалена. Со следующего запуска Verify выберет команду по файлам проекта.")],
          "Вернуть автоподбор",async()=>{
            await api(prefix+"/commands",{...row,action:"reset"});
            return refreshCommands;
          })));
      }
    }
    if(!demo && rows.length) commands.append(el("small",
      "Автоподбор учитывает файлы рабочего дерева при запуске Verify. Сохранённая команда заменяет автоподбор для её языка и назначения.","muted"));
    commands.append(btn("Добавить команду",()=>editCommand()));
  }
  prompts.append(el("h2","Промпты ролей"));
  const phase=field("Фаза","select",{items:Object.entries(phases)});
  const role=field("Роль","select",{items:[
    ["executor","Исполнитель"],["reviewer","Ревьюер · общий промпт"],
    ["reviewer:judge","Судья"],["reviewer:security","Безопасность"],
    ["reviewer:correctness","Корректность"],["reviewer:architecture_compliance","Соответствие архитектуре"],
    ["reviewer:test_completeness","Полнота тестов"],
    ["reviewer:adversarial","Арбитр"],
  ]});
  const hist=field("Сохранённая версия","select");
  const prompt=field("Текст промпта","textarea",{hint:"Сохранённая версия действует со следующего запуска. Общий промпт заменяет встроенные инструкции всех ревьюеров фазы, кроме тех, у кого есть своя версия."});
  prompt.input.rows=12;
  let versions=[],request=0,originalText="",originalVersion="",originalPhase=phase.input.value,originalRole=role.input.value;
  trackDraft(prompts, () => prompt.input.value !== originalText);
  function showVersion() {
    originalVersion = hist.input.value;
    originalText = versions.find(x => String(x.version) === originalVersion)?.text || "";
    prompt.input.value = originalText;
  }
  const feedback=el("small", "", "muted");
  feedback.setAttribute("role", "status");
  const save=btn("Сохранить версию",async()=>{
    feedback.textContent="";
    phase.input.disabled=role.input.disabled=prompt.input.disabled=hist.input.disabled=true;
    try {
      const saved=await api(prefix+"/prompts",{phase:phase.input.value,role:role.input.value,text:prompt.input.value});
      graph?.updatePrompt?.(phase.input.value,role.input.value,saved);
      originalText=prompt.input.value;
      await reloadPrompts();
      if (!feedback.textContent) feedback.textContent="Версия промпта сохранена.";
    } catch (error) {
      feedback.textContent=error.message;
    } finally {
      phase.input.disabled=role.input.disabled=prompt.input.disabled=false;
      hist.input.disabled=!versions.length;
    }
  },"primary");
  async function reloadPrompts(){
    feedback.textContent="";
    const n=++request; save.disabled=true;prompt.input.disabled=true;hist.input.disabled=true;
    const phaseId=phase.input.value;
    const reviewersOnly=phaseId==="review" || phaseId==="approve";
    if (reviewersOnly && role.input.value==="executor") role.input.value="reviewer";
    role.input.querySelector('[value="executor"]').disabled=reviewersOnly;
    const roleId=role.input.value;
    try{
      const data=await api(prefix+"/prompts?"+new URLSearchParams({phase:phaseId,role:roleId}));
      const common = !data.length && roleId.startsWith("reviewer:")
        ? (await api(prefix+"/prompts?"+new URLSearchParams({phase:phaseId,role:"reviewer"}))).at(-1) : null;
      if(n!==request) return;
      versions=[{version:0,text:factoryPrompt(phaseId,roleId),label:"Встроенная инструкция"},...data];
      if(common) versions.push({version:"common",text:common.text,label:"Общая инструкция · версия "+common.version});
      hist.input.replaceChildren(...versions.map(x=>new Option(x.label || "Версия "+x.version,x.version)));
      hist.input.value=String(versions.at(-1).version);
      showVersion();
      originalRole=roleId;originalPhase=phaseId;
    } catch(e){
      if(n!==request) return;
      phase.input.value=originalPhase;role.input.value=originalRole;
      role.input.querySelector('[value="executor"]').disabled=["review","approve"].includes(originalPhase);
      feedback.textContent=e.message;
    } finally {
      if(n===request){
        prompt.input.disabled=false;save.disabled=false;hist.input.disabled=!versions.length;
      }
    }
  }
  async function changePrompt(event){
    if(prompt.input.value!==originalText && !await confirmDiscard(root.closest("dialog") || document.body)){
      phase.input.value=originalPhase;role.input.value=originalRole;hist.input.value=originalVersion;return;
    }
    if(event.target===hist.input) showVersion();
    else await reloadPrompts();
  }
  phase.input.onchange=role.input.onchange=hist.input.onchange=changePrompt;
  prompt.input.oninput=()=>{feedback.textContent="";};
  const actions=el("div",undefined,"row");
  actions.append(save,feedback);
  prompts.append(phase.wrap,role.wrap,hist.wrap,prompt.wrap,actions);
  await Promise.all([refreshCommands(),reloadPrompts()]);
}
window.addEventListener("hashchange",async event=>{
  if (hasDraft() && !await confirmDiscard(document.querySelector("dialog[open]") || document.body)) {
    history.pushState(null, "", event.oldURL);
    return;
  }
  if ($("dialog").open) $("dialog").close();
  render().catch(e=>notice(e.message));
});
async function migratePreviewLink() {
  const url = new URL(location.href);
  const query = url.searchParams;
  const keys = ["project","task","view","kind","story","panel","q"];
  if (url.hash || !keys.some(key => query.has(key))) return;
  const project = projects.find(p => p.id === query.get("project")) || projects[0];
  if (!project) return;
  const tasks = await api("/projects/" + esc(project.id) + "/workspace");
  const task = tasks.find(t => t.id === query.get("task")) || tasks[0];
  const view = query.get("view");
  const inspector = task && !view && (query.has("panel") || query.has("story"));
  const params = new URLSearchParams(hashFor(project.id, inspector ? "graph" : "tasks", task?.id));
  for (const key of inspector ? ["panel","story"] : ["q"]) {
    if (query.get(key)) params.set(key, query.get(key));
  }
  if (!inspector && view && view !== "kanban" && task) params.set("detail", view);
  for (const key of keys) query.delete(key);
  url.hash = params.toString();
  history.replaceState(null, "", url);
}
async function init(){
  try{
    const label = $("session-label");
    label.lastElementChild.textContent = demo ? "ДЕМО · В ПАМЯТИ" : "Локально";
    label.classList.toggle("demo-session", demo);
    label.title = demo ? "Демоданные хранятся до перезагрузки страницы" : "Локальный Python-сервер";
    $("switch-session").hidden = !demo || hostedDemo;
    if (demo) {
      api = await (await import("./demo-api.js")).createDemoApi();
    } else {
      token = (await localApi("/session")).token;
    }
    projects = await api("/projects");
    if (demo) await migratePreviewLink();
    else if(!location.hash && projects[0]?.factory_enabled)
      history.replaceState(null,"","#"+hashFor(projects[0].id,"factory"));
    await render();
  }catch(e){notice(e.message);$("content").replaceChildren(btn("Подключиться повторно",init));}
}
$("open-connections").onclick = () => showConnections(api,demo,async () => {
  try {
    if (graph?.updateModels) graph.updateModels(await api("/models"));
  } catch (error) { notice(error.message); }
});
init();


