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
export function setupDesktop() {
  for (const [id,glyph] of Object.entries({"collapse-sidebar":"panel-left","expand-sidebar":"panel-left",
    "new-task":"square-pen","open-project":"folder-plus","open-commands":"search","open-connections":"boxes"})) {
    byId(id).prepend(icon(glyph));
  }
  byId("collapse-sidebar").onclick = () => {setPanel(false); byId("expand-sidebar").focus();};
  byId("expand-sidebar").onclick = () => {
    setPanel(true);
    byId("collapse-sidebar").focus();
  };
  document.querySelector(".drawer-shade").onclick = closeDrawer;
  compact.addEventListener("change",() => {
    document.querySelector(".composer").classList.remove("drawer-open");
    document.querySelector(".app-main").inert = false;
    setPanel(!compact.matches && !document.querySelector(".composer").classList.contains("side-closed"));
  });
  document.addEventListener("keydown",event => {
    if (event.key === "Escape" && compact.matches && !document.querySelector("dialog[open]") &&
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
export function projectTree(projects,current,overview,tid,{api,el,btn,go,create}) {
  const tree = byId("project-tree"), scroll = tree.scrollTop;
  tree.replaceChildren();
  byId("new-task").hidden = !current;
  byId("new-task").onclick = () => create(current);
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
    add.title = "Создать задачу в "+project.name;
    add.setAttribute("aria-label",add.title);
    add.append(icon("plus"));
    toggle.title = project.path;
    function reflect(){
      list.hidden = folded.has(project.id);
      toggle.setAttribute("aria-expanded",String(!list.hidden));
      toggle.replaceChildren(icon(list.hidden?"folder":"folder-open"),el("span",project.name));
    }
    function draw(tasks) {
      list.replaceChildren(...tasks.map(task => sideTask(task,active && task.id===tid,
        ()=>go(project.id,"tasks",task.id),{el,btn})));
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
    header.append(toggle,add);
    group.append(header,list);
    tree.append(group);
    if(active && overview) slot=list;
    else {
      if(taskIndex.has(project.id)) draw(taskIndex.get(project.id));
      load();
    }
  }
  tree.scrollTop=scroll;
  return slot;
}

export function desktopTabs({el,btn,board,graph,journal,reports},current) {
  const bar=el("nav",undefined,"desktop-tabs");
  bar.setAttribute("aria-label","Рабочая область задачи");
  for (const [id,label,glyph,action] of [
    ["board","Канбан","columns-3",board],["graph","Карта фаз","workflow",graph],["log","Журнал","scroll-text",journal],
    ["reports","Отчёты","folder-open",reports],
  ]) {
    const tab=btn(label,action,"desktop-tab");
    tab.prepend(icon(glyph));
    tab.dataset.view=id;
    if(id===current) tab.setAttribute("aria-current","page");
    if(id==="board" && current!=="board") tab.setAttribute("aria-label","Все задачи · Канбан");
    if(id==="graph" && current==="board") {
      tab.setAttribute("aria-label","Карта фаз · Открыть пульт");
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
