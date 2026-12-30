import {icon} from "./shell.js";
import {phaseNames, isEnabled} from "./transition-plan.js";

const byId = id => document.getElementById(id);
const compact = matchMedia("(max-width: 980px)");
const folded = new Set();
const taskIndex = new Map();
const states = {running:"В работе", waiting:"Ожидает решения", done:"Завершена", failed:"Ошибка", stopped:"Остановлена"};
export const phaseIcons = {enrich:"scan-text", architect:"network", plan:"list-tree", test_first:"flask-conical",
  build:"code-xml", verify:"shield-check", review:"scan-eye", approve:"circle-check-big"};

export function taskStatus(task) {
  if (task.status === "done" && task.project_review) return "Ревью завершено";
  if (task.status === "done" && task.planning_only) return "Планирование завершено";
  return states[task.status] || "Бэклог";
}
function age(time) {
  if (!time) return "";
  const mins = Math.floor((Date.now() - Date.parse(time)) / 60000);
  if (!Number.isFinite(mins)) return "";
  return mins < 1 ? "сейчас" : mins < 60 ? mins+" мин" : mins < 1440 ? Math.floor(mins/60)+" ч" : Math.floor(mins/1440)+" д";
}
export function sideTask(task, selected, action, {el,btn}, active = false) {
  const button = btn("",action,active ? "project-task-select" : "side-task");
  const name = task.prompt.split("\n")[0] || task.id;
  button.dataset.id = task.id;
  button.setAttribute("aria-pressed",String(selected));
  button.append(el("i",undefined,"side-dot"),el("strong",name),el("small",undefined,"task-age"),
    el("span",undefined,"sr-only"));
  reflectTask(button,task);
  return button;
}

function reflectTask(button,task) {
  const phase = phaseNames[task.phase];
  const status = taskStatus(task) + (phase && task.phase !== "complete" ? " · "+phase : "");
  const percent = task.story_count ? Math.round(task.progress_sum / task.story_count)+"%" : "";
  const summary = [task.id,status,percent].filter(Boolean).join(" · ");
  button.dataset.state = task.status || "backlog";
  button.title = button.querySelector("strong").textContent+" · "+summary;
  button.querySelector(".task-age").textContent = age(task.updated_at);
  button.querySelector(".sr-only").textContent = summary;
}

export function reflectRun(run) {
  const button = byId("project-tree").querySelector('.side-task[aria-pressed=true]');
  if (!button || button.dataset.id !== run.task_id) return;
  reflectTask(button,{...run,id:run.task_id});
}

function setPanel(open) {
  const shell = document.querySelector(".composer");
  shell.classList.toggle(compact.matches ? "drawer-open" : "side-closed",compact.matches ? open : !open);
  byId("expand-sidebar").setAttribute("aria-expanded",String(open));
  document.querySelector(".app-main").inert = open && compact.matches;
}
export function closeDrawer() {
  if (compact.matches) setPanel(false);
}
function bindSidebarMenu(trigger,menu) {
  menu.addEventListener("toggle",event=>{
    if(event.newState!=="open") return;
    if(menu.classList.contains("project-menu")) {
      const rect=trigger.getBoundingClientRect();
      const below=rect.bottom+4;
      const top=below+menu.offsetHeight<=innerHeight-8 ? below : rect.top-menu.offsetHeight-4;
      menu.style.top=Math.max(8,top)+"px";
      menu.style.left=Math.max(8,rect.right-menu.offsetWidth)+"px";
    }
    if(trigger.matches(":focus-visible")) {
      menu.querySelector("button")?.focus({preventScroll:true});
    }
  });
  menu.addEventListener("click",event=>{
    const item=event.target.closest("button,a");
    if(item && item.id!=="theme") menu.hidePopover();
  },true);
  menu.addEventListener("keydown",event=>{
    if(!["ArrowUp","ArrowDown"].includes(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    const items=[...menu.querySelectorAll("button:not(:disabled),a:not([hidden])")];
    const index=items.indexOf(document.activeElement);
    items[(index+(event.key==="ArrowUp"?-1:1)+items.length)%items.length].focus();
  });
}
function setupSidebarWidth() {
  const grip=byId("sidebar-resize"), side=byId("sidebar"), shell=document.querySelector(".composer");
  const key="composer.sidebarWidth", min=228;
  const max=()=>Math.min(520,innerWidth-680);
  const clamp=value=>Math.round(Math.max(min,Math.min(max(),value)));
  let preferred=0, drag=null;
  try { preferred=Number(localStorage.getItem(key)) || 0; } catch {}
  function draw(width=preferred) {
    if(width && !compact.matches) shell.style.setProperty("--side-width",clamp(width)+"px");
    else shell.style.removeProperty("--side-width");
    grip.setAttribute("aria-valuemin",min);
    grip.setAttribute("aria-valuemax",Math.max(min,max()));
    grip.setAttribute("aria-valuenow",side.offsetWidth || min);
  }
  function save(width) {
    preferred=width ? clamp(width) : 0;
    draw();
    try {
      if(preferred) localStorage.setItem(key,String(preferred));
      else localStorage.removeItem(key);
    } catch {}
  }
  grip.onpointerdown=e=>{
    if(e.button!==0 || !e.isPrimary || compact.matches) return;
    drag={id:e.pointerId,x:e.clientX,width:side.offsetWidth};
    grip.setPointerCapture(e.pointerId);
    grip.dataset.dragging="";
  };
  grip.onpointermove=e=>{
    if(e.pointerId===drag?.id) draw(clamp(drag.width+e.clientX-drag.x));
  };
  grip.onpointerup=e=>{
    if(e.pointerId===drag?.id && e.clientX!==drag.x) save(clamp(drag.width+e.clientX-drag.x));
  };
  grip.onlostpointercapture=()=>{
    drag=null;
    delete grip.dataset.dragging;
    draw();
  };
  grip.ondblclick=()=>save(0);
  grip.onkeydown=e=>{
    const delta=e.shiftKey ? 40 : 10;
    const widths={ArrowLeft:side.offsetWidth-delta, ArrowRight:side.offsetWidth+delta, Home:min, End:max(), Enter:0};
    if(!Object.hasOwn(widths,e.key)) return;
    e.preventDefault();
    save(widths[e.key]);
  };
  window.addEventListener("resize",()=>draw());
  draw();
}
export function setupDesktop() {
  setupSidebarWidth();
  byId("open-commands").title+=" · "+(/Mac|iPhone|iPad/.test(navigator.platform)?"⌘K":"Ctrl+K");
  for (const [id,glyph] of Object.entries({"collapse-sidebar":"panel-left","expand-sidebar":"panel-left",
    "open-project":"folder-plus","open-commands":"search","open-settings":"settings-2","open-connections":"boxes"})) {
    byId(id).prepend(icon(glyph));
  }
  bindSidebarMenu(byId("open-settings"),byId("settings-menu"));
  const hideMenus=()=>byId("sidebar").querySelector(":popover-open")?.hidePopover();
  byId("project-tree").addEventListener("scroll",hideMenus);
  window.addEventListener("resize",hideMenus);
  byId("collapse-sidebar").onclick = () => {setPanel(false); byId("expand-sidebar").focus();};
  byId("expand-sidebar").onclick = () => {
    setPanel(true);
    byId("collapse-sidebar").focus();
  };
  document.querySelector(".drawer-shade").onclick = closeDrawer;
  compact.addEventListener("change",() => {
    hideMenus();
    document.querySelector(".composer").classList.remove("drawer-open");
    document.querySelector(".app-main").inert = false;
    setPanel(!compact.matches && !document.querySelector(".composer").classList.contains("side-closed"));
  });
  document.addEventListener("keydown",event => {
    if (event.key === "Escape" && compact.matches && !byId("sidebar").querySelector(":popover-open") && !document.querySelector("dialog[open]") &&
        document.querySelector(".drawer-open")) {
      closeDrawer();
      byId("expand-sidebar").focus();
    }
  });
  closeDrawer();
}
export function indexTasks(id,tasks) { taskIndex.set(id,tasks); }
export function taskSearch(projects,go) {
  return projects.flatMap(p => (taskIndex.get(p.id) || []).map(t => ({
    label:p.name+" · "+t.id+" · "+t.prompt.split("\n")[0], action:()=>go(p.id,"tasks",t.id),
  })));
}
export function groupTasks(host, tasks, row, {el,btn,open,project,tools,active=false,selected}) {
  const ordinary=tasks.filter(t=>!t.factory);
  const items=tasks.filter(t=>t.factory);
  const archive=items.filter(t=>["done","cancelled","stopped"].includes(t.status)).reverse();
  const live=items.filter(t=>!["done","cancelled","stopped"].includes(t.status));
  const folded=host.querySelector(".factory-children")?.hidden || false;
  const expanded=host.querySelector(".factory-archive")?.open || archive.some(t=>t.id===selected);
  if(!active && !items.length && project.factory_enabled===undefined) {
    host.replaceChildren(...ordinary.map(row));
    return;
  }
  const heading=el("div",null,"factory-nav");
  const link=btn("",open,"factory-link");
  link.title=project.factory_name || "Фабрика";
  link.append(icon("activity"),el("span",link.title));
  if(live.length) link.append(el("small",String(live.length)));
  link.setAttribute("aria-pressed",String(active));
  const children=el("div",null,"factory-children");
  children.hidden=folded;
  const toggle=btn("",()=>{children.hidden=!children.hidden;sync();},"factory-fold");
  function sync(){
    toggle.setAttribute("aria-expanded",String(!children.hidden));
    toggle.setAttribute("aria-label",children.hidden?"Развернуть задачи фабрики":"Свернуть задачи фабрики");
    toggle.replaceChildren(icon("chevron-right"));
  }
  sync();
  toggle.hidden=!items.length;
  heading.append(link,toggle);
  const more=btn("",tools,"icon-button factory-tools");
  more.title="Инструменты фабрики · "+link.title;
  more.setAttribute("aria-label",more.title);
  more.setAttribute("aria-haspopup","dialog");
  more.append(icon("ellipsis"));
  heading.append(more);
  function card(t) {
    const button=row(t);
    const title=button.querySelector("strong");
    title.textContent="#"+t.number+"  "+title.textContent;
    return button;
  }
  children.append(...live.slice(0,40).map(card));
  if(live.length>40){
    let size=40;
    const expand=btn("Показать ещё",()=>{
      expand.before(...live.slice(size,size+40).map(card));
      size+=40;if(size>=live.length)expand.remove();
    });
    children.append(expand);
  }
  if(archive.length){
    const details=el("details",null,"factory-archive");
    details.append(el("summary","Archive · "+archive.length));
    function fill(){if(details.open && details.children.length===1) details.append(...archive.map(card));}
    details.ontoggle=fill;
    details.open=expanded;
    fill();
    children.append(details);
  }
  host.replaceChildren(heading,children);
  if(items.length && ordinary.length) host.append(el("small","Standalone tasks","factory-others"));
  host.append(...ordinary.map(row));
}

export function projectTree(projects,current,overview,tid,{api,el,btn,go,create,projectLinks,factoryBoard,factoryTools,board}) {
  const tree = byId("project-tree"), scroll = tree.scrollTop;
  tree.replaceChildren();
  let slot;
  for (const project of projects) {
    const active = project.id === current?.id;
    const group = el("section",undefined,"project-group");
    const header = el("div",undefined,"folder-heading");
    const list = el("div",undefined,"folder-tasks");
    const toggle = btn("",() => {
      if (list.hidden) folded.delete(project.id); else folded.add(project.id);
      reflect();
      if (!list.hidden && !list.childElementCount) load();
    },"folder-toggle");
    const add = btn("",()=>create(project),"icon-button");
    add.title = "Создать задачу или фабрику в "+project.name;
    add.setAttribute("aria-haspopup","dialog");
    add.setAttribute("aria-label",add.title);
    add.append(icon("plus"));
    toggle.title = project.path;
    function reflect(){
      list.hidden = folded.has(project.id);
      toggle.setAttribute("aria-expanded",String(!list.hidden));
      toggle.replaceChildren(icon(list.hidden?"folder":"folder-open"),el("span",project.name));
    }
    function draw(tasks) {
      groupTasks(list,tasks,task=>sideTask(task,active && task.id===tid,
        ()=>go(project.id,"tasks",task.id),{el,btn}),{el,btn,selected:active && tid,
          project,open:()=>factoryBoard(project),tools:()=>factoryTools(project),active:board && active});
      if(!tasks.length) list.append(btn("Открыть проект",()=>go(project.id,"tasks"),"empty-folder"));
    }
    async function load() {
      if (active && overview) return;
      try {
        const tasks = await api("/projects/"+encodeURIComponent(project.id)+"/workspace");
        if (!group.isConnected) return;
        indexTasks(project.id,tasks);
        draw(tasks);
      } catch {
        if (group.isConnected) list.replaceChildren(btn("Повторить загрузку",load,"empty-folder"));
      }
    }
    if (active) folded.delete(project.id);
    reflect();
    const menu=el("nav",undefined,"project-menu");
    menu.id="project-menu-"+project.id;
    menu.popover="auto";
    const more=el("button",undefined,"icon-button project-menu-trigger");
    more.type="button";
    more.title="Разделы проекта · "+project.name;
    more.setAttribute("aria-label",more.title);
    menu.setAttribute("aria-label",more.title);
    more.setAttribute("popovertarget",menu.id);
    more.append(icon("ellipsis"));
    projectLinks(project,menu);
    bindSidebarMenu(more,menu);
    header.append(toggle,add,more,menu);
    group.append(header,list);
    tree.append(group);
    if(active && board) {
      slot=draw;
    } else if(active && overview) slot=list;
    else {
      if(taskIndex.has(project.id)) draw(taskIndex.get(project.id));
      load();
    }
  }
  tree.scrollTop=scroll;
  return slot;
}

export function factoryMapToggle(root,btn,scope) {
  const key="composer:factory-map-hidden:"+scope;
  const toggle=btn("",()=>{
    const hidden=toggle.getAttribute("aria-pressed")==="true";
    reflect(hidden);
    try {
      if(hidden) localStorage.setItem(key,"1");
      else localStorage.removeItem(key);
    } catch { /* The toggle still works when browser storage is disabled. */ }
  },"factory-map-toggle");
  toggle.append(icon("factory"));
  toggle.setAttribute("aria-label","Карта фабрики");
  function reflect(hidden) {
    root.classList.toggle("phase-map-only",hidden);
    toggle.setAttribute("aria-pressed",String(!hidden));
    toggle.title=hidden?"Показать карту фабрики и дашборды":"Скрыть карту фабрики и дашборды";
  }
  let hidden=false;
  try { hidden=localStorage.getItem(key)==="1"; } catch {}
  reflect(hidden);
  return toggle;
}

export function desktopTabs({el,btn,board,graph,journal,reports,ledger},current) {
  const bar=el("nav",undefined,"desktop-tabs");
  bar.setAttribute("aria-label",board?"Рабочая область задачи":"Рабочая область фабрики");
  for (const [id,label,glyph,action] of [
    ["board","Kanban","columns-3",board],["graph","Workflow","workflow",graph],
    ["journal","Journal","layers",ledger],["log","Logs","scroll-text",journal],
    ["reports","Results","folder-open",reports],
  ]) {
    if(!action) continue;
    const tab=btn(label,action,"desktop-tab");
    tab.prepend(icon(glyph));
    tab.dataset.view=id;
    if(id===current) tab.setAttribute("aria-current","page");
    if(id==="board" && current!=="board") tab.setAttribute("aria-label","Все задачи · Kanban");
    if(id==="graph" && current==="board") {
      tab.setAttribute("aria-label","Workflow · Открыть пульт");
      tab.title="Открыть пульт и настроить фазы";
    }
    bar.append(tab);
  }
  return bar;
}

export function phaseDock({el,btn,open,collapsed,onToggle},config,run,task,stories) {
  const dock=el("section",undefined,"phase-dock");
  const heading=el("header"), flow=el("div",undefined,"phase-flow");
  const full=btn("",()=>open(),"icon-button");
  full.title="Развернуть карту фаз";
  full.setAttribute("aria-label",full.title);
  full.append(icon("maximize-2"));
  const collapse=btn("",()=>{
    show(flow.hidden);
    onToggle(flow.hidden);
  },"icon-button");
  function show(visible){
    flow.hidden=!visible;
    collapse.setAttribute("aria-expanded",String(visible));
    collapse.title=visible?"Свернуть карту":"Показать карту";
    collapse.setAttribute("aria-label",collapse.title);
    collapse.replaceChildren(icon(visible?"chevron-down":"chevron-up"));
  }
  show(!collapsed);
  heading.append(icon("workflow"),el("h3","Карта фаз"));
  const simulated=!run && stories.find(s=>s.stage[0]==="build");
  const current=run?.phase || simulated?.stage[0], sid=run?.story_id || simulated?.id;
  const focused=run?.stories?.find(s=>s.id===sid) || simulated;
  if(sid && ["running","waiting"].includes(task.status)) {
    const info=el("span",undefined,"dock-story");
    info.append(el("b",sid),focused?.title || "");
    info.title=sid+" · "+(focused?.title || "");
    heading.append(info);
  }
  heading.append(full,collapse);
  dock.append(heading,flow);
  const phases=config?.phases;
  if(!phases) return dock;
  const order=Object.keys(phaseIcons);
  const stages=order.filter(id=>phases[id] && isEnabled(phases,id));
  const demoProgress=!run && stories.some(s=>s.stage[0]!=="backlog");
  for (const id of stages) {
    const passes=task.phase_passes?.[id];
    const total=run ? run.stories?.length || 0 : stories.length;
    const perStory=total && (id==="test_first" || (phases.build.enabled && ["build","verify","review"].includes(id)));
    const active=current===id && ["waiting","running"].includes(task.status);
    const count=demoProgress ? stories.filter(s=>s.stage[0]==="done" ||
      order.indexOf(s.stage[0])>order.indexOf(id)).length : passes?.count || 0;
    const complete=perStory ? count===total : demoProgress ? (id==="approve" ? count===total : count>0) : passes?.whole;
    const node=btn("",()=>open(id),"station");
    node.dataset.phaseId=id;
    node.title="Открыть фазу "+phaseNames[id];
    node.classList.toggle("passed",Boolean(complete));
    node.classList.toggle("current",active);
    const tile=el("span",undefined,"phase-tile");
    tile.append(icon(phaseIcons[id]));
    if(complete && !active) tile.append(icon("check"));
    const caption=el("span",undefined,"station-caption");
    caption.append(el("strong",phaseNames[id]));
    const showCount=perStory && (run||demoProgress);
    if(showCount) caption.append(el("small",count+"/"+total));
    const status=active ? taskStatus(task) : complete ? "Фаза пройдена" : run ? "Ожидание" : "Включено";
    node.title+=" · "+status+(showCount?" · "+count+" из "+total+" Story":"");
    node.setAttribute("aria-label",node.title);
    node.append(tile,caption);
    if(run || demoProgress) {
      const rail=el("span",undefined,"station-track"),fill=el("i");
      fill.style.width=(perStory?100*count/total:complete?100:0)+"%";
      rail.append(fill); node.append(rail);
    }
    flow.append(node);
  }
  if(!stages.length) flow.append(el("small","Включите фазы на карте"));
  return dock;
}
