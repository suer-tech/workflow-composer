import {icon} from "./shell.js";
import {openWorkspaceDetails} from "./workspace-details.js";
import {readableText} from "./workspace-description.js";

import {groupTasks, desktopTabs, indexTasks, closeDrawer, sideTask, taskStatus, phaseDock} from "./desktop.js";

const statusStages = [["backlog","В очереди"],["build","В работе"],["review","На проверке"],["done","Готово"]];
function statusStage(stage) {
  return ({backlog:"backlog",verify:"review",review:"review",done:"done"})[stage] || "build";
}
const stages = [
  ["backlog", "Бэклог", 0], ["test_first", "Test-First", 20], ["build", "Build", 40],
  ["verify", "Verify", 60], ["review", "Review", 80], ["done", "Завершено", 100],
];
const prepareStages = [["enrich", "Enrich", 0], ["architect", "Architect", 0], ["plan", "Plan", 0]];
const allStages = [stages[0], ...prepareStages, ...stages.slice(1)];
const stageById = new Map(allStages.map(entry => [entry[0], entry]));

function taskGroups(hierarchy, run, phases) {
  const groups = (hierarchy.draft ?? hierarchy.accepted).map(epic => ({...epic, stories: [...epic.stories]}));
  const assigned = new Set(groups.flatMap(group => group.stories.map(s => s.id)));
  const outside = (run?.stories || []).filter(s => !assigned.has(s.id));
  if (outside.length) groups.push({id: "", title: "Story запуска без Epic", stories: outside, ungrouped: true});
  for (const group of groups) {
    group.stories = group.stories.map(story => {
      const phase = Object.hasOwn(phases, story.id) ? phases[story.id] : "backlog";
      const stage = stageById.get(phase || "backlog");
      return {...story, stage};
    });
    group.progress = group.stories.length
      ? group.stories.reduce((sum, story) => sum + story.stage[2], 0) / group.stories.length
      : 0;
    group.stage = stages[Math.floor(group.progress / 20)];
    const states = new Set(group.stories.map(s => statusStage(s.stage[0])));
    group.statusColumn = !states.size || (states.size === 1 && states.has("backlog")) ? "backlog"
      : states.has("build") || states.has("backlog") ? "build" : states.has("review") ? "review" : "done";
  }
  return groups;
}

export async function mountProjectWorkspace(root, project, {el, btn, api, openTask, openFactoryBoard, openFactoryTools, createTask, onSelect, field, slot, demo}) {
  const loadTasks = () => api("/projects/" + encodeURIComponent(project.id) + "/workspace");
  let tasks = await loadTasks();
  const state = new URLSearchParams(location.hash.slice(1));
  let detailId = state.get("detail");
  let detailKind = state.get("kind");
  let selected, refreshDetail, resizeDetail;
  let stageId = state.get("stage");
  // Existing deep links refer to individual phase columns.
  let byPhase = state.has("group") ? state.get("group")==="phase" : state.has("t") || state.get("v")==="board";
  let filterId = state.get("filter") || "all";
  let dockCollapsed = false;
  const phone = matchMedia("(max-width: 720px)");
  root.className = "project-workspace";
  const intro = el("header", undefined, "project-intro");
  const title = el("div"), name = el("h1", project.name), cursor = el("span", "_");
  cursor.setAttribute("aria-hidden", "true");
  name.append(cursor);
  title.append(name, el("p", project.path));
  intro.append(title);
  const metrics = ["Задачи", "Story", "Выполнено"].map(label => {
    const stat = el("div", undefined, "project-stat");
    const value = el("strong");
    stat.append(value, el("span", label));
    intro.append(stat);
    return value;
  });
  function updateMetrics() {
    const stories = tasks.reduce((total, task) => total + task.story_count, 0);
    const progress = tasks.reduce((total, task) => total + task.progress_sum, 0);
    metrics[0].textContent = String(tasks.length).padStart(2, "0");
    metrics[1].textContent = String(stories).padStart(2, "0");
    metrics[2].textContent = (stories ? Math.round(progress / stories) : 0) + "%";
  }
  updateMetrics();
  const stats = el("details",undefined,"project-metrics");
  const caption = el("summary","Сводка проекта");
  stats.append(caption,intro);
  if (root.isConnected) document.querySelector(".topbar .top-right").before(stats);
  if (!project.available) {
    root.append(el("p", "Папка проекта недоступна. Восстановите её по указанному пути, чтобы запускать задачи.", "path-warning"));
  } else if (project.git_error) {
    root.append(el("p", "Ошибка чтения Git: " + project.git_error, "path-warning"));
  }

  const layout = el("div", undefined, "project-layout");
  const list = el("section", undefined, "project-tasks"), detail = el("section", undefined, "project-detail");
  detail.setAttribute("aria-label", "Обзор задачи");
  list.setAttribute("aria-label","Задачи текущего проекта");
  const search = el("input", undefined, "search");
  search.type = "search";
  search.placeholder = "Поиск по задачам";
  search.setAttribute("aria-label", "Поиск по ID или постановке");
  search.value = state.get("q") || "";
  const items = el("div", undefined, "project-task-list");
  list.append(search, items);
  slot.append(list);
  layout.append(detail);
  root.append(layout);
  const observer = new ResizeObserver(() => resizeDetail?.());
  observer.observe(detail);

  function updateAddress() {
    const params = new URLSearchParams({p: project.id, v: "tasks"});
    if (selected) params.set("t", selected.id);
    params.set("group",byPhase?"phase":"status");
    if (filterId!=="all") params.set("filter",filterId);
    if (stageId) params.set("stage", stageId);
    if (search.value) params.set("q", search.value);
    if (detailId) {
      params.set("detail", detailId);
      if (detailKind) params.set("kind", detailKind);
    }
    history.replaceState(null, "", "#" + params.toString());
  }

  function progress(value, name) {
    const meter = el("div", undefined, "workspace-progress");
    const track = el("progress", undefined, "segmented-meter");
    track.max = 100;
    track.value = value;
    track.setAttribute("aria-label", "Прогресс " + name);
    meter.append(track, el("b", Math.round(value) + "%"));
    return meter;
  }

  function selection(task) {
    if ((selected?.id ?? state.get("t")) !== task?.id) {
      detailId = stageId = null;
      filterId = "all";
    }
    selected = task;
    refreshDetail = resizeDetail = null;
    if (root.isConnected) onSelect(task);
    for (const button of items.querySelectorAll(".project-task-select")) {
      button.setAttribute("aria-pressed", String(button.dataset.id === task?.id));
    }
    detail.replaceChildren();
    if (!task) {
      const box = el("div", undefined, "workspace-empty");
      if (tasks.length) {
        box.append(el("h2", "Совпадений нет"), el("p", "Попробуйте другой ID или слова из постановки."));
      } else {
        box.append(el("h2", "В проекте ещё нет задач"),
          el("p", "Создайте задачу с постановкой, затем выберите фазы и условия проверки."),
          btn("Создать первую задачу", createTask, "primary"));
      }
      detail.append(box);
      return;
    }
    const section = el("div", undefined, "detail-heading");
    const label = el("div", undefined, "detail-heading-copy");
    const [first, ...rest] = task.prompt.split("\n");
    label.append(el("h2", first || task.id));
    const raw = rest.join("\n").trim();
    const description = el("p", raw, "task-description");
    const expand = btn("Показать полностью", () => {
      const open = description.classList.toggle("expanded");
      description.textContent = open ? readableText(raw) : raw;
      expand.setAttribute("aria-expanded", String(open));
      expand.textContent = open ? "Свернуть" : "Показать полностью";
    }, "expand-description");
    expand.setAttribute("aria-expanded", "false");
    if (description.textContent) {
      const descriptionPanel = el("details",undefined,"board-prompt");
      descriptionPanel.append(el("summary","Постановка задачи"),description,expand);
      descriptionPanel.ontoggle = () => resizeDetail?.();
      label.append(descriptionPanel);
    }
    const toolbar = el("div", undefined, "workspace-toolbar");
    const details = btn("Детали задачи", () => openDetails({}));
    details.prepend(icon("panel-right"));
    const addEpic = btn("+ Epic", () => openDetails({add: "epic"}));
    const addStory = btn("+ Story", () => openDetails({add: "story", epicIndex: 0}));
    addEpic.disabled = addStory.disabled = details.disabled = true;
    const quick=el("details",undefined,"board-add");
    const trigger=el("summary");
    trigger.title="Добавить Epic или Story";
    trigger.setAttribute("aria-label",trigger.title);
    trigger.append(icon("plus"));
    const options=el("div");
    options.append(addEpic,addStory);
    quick.append(trigger,options);
    quick.addEventListener("keydown",event=>{
      if(event.key==="Escape") {quick.open=false;trigger.focus();}
    });
    quick.addEventListener("focusout",event=>{
      if(!quick.contains(event.relatedTarget)) quick.open=false;
    });
    toolbar.append(details,quick);
    section.append(label,toolbar);
    const status = el("span",undefined,"board-state");
    const hint = el("small", undefined, "workspace-tree-summary");
    const statsRow = el("div",undefined,"board-stats");
    const overall = el("div",undefined,"board-completion");
    statsRow.append(status,hint,overall);
    const nav = desktopTabs({el,btn,board:()=>tree.scrollIntoView({block:"nearest"}),
      graph:()=>openTask(task,"graph"),
      journal:()=>openTask(task,"graph",{section:"log",panel:"log"}),
      reports:()=>openTask(task,"graph",{section:"reports"})},"board");
    const grouping=el("select"), filterSelect=el("select");
    grouping.setAttribute("aria-label","Группировка карточек");
    grouping.add(new Option("По статусу","status"));
    grouping.add(new Option("По фазам","phase"));
    grouping.value=byPhase?"phase":"status";
    grouping.onchange=()=>{
      byPhase=grouping.value==="phase";
      stageId=undefined;
      draw();
    };
    filterSelect.setAttribute("aria-label","Фильтр карточек");
    filterSelect.onchange=()=>{filterId=filterSelect.value;stageId=undefined;draw();};
    for (const [select,glyph] of [[grouping,"list-filter"],[filterSelect,"sliders-horizontal"]]) {
      const label=el("label",undefined,"board-select");
      label.title=select.getAttribute("aria-label");
      label.append(icon(glyph),select);
      nav.append(label);
    }
    detail.append(section, statsRow, nav);
    const dockHost = el("div",undefined,"board-dock");
    const feedback = el("div", undefined, "workspace-data-error");
    feedback.setAttribute("role", "status");
    const tree = el("div");
    tree.append(el("p", "Загрузка иерархии…", "muted"));
    const tabs = el("div", undefined, "phase-tabs");
    tabs.setAttribute("role", "group");
    tabs.setAttribute("aria-label", "Фазы задачи");
    detail.append(feedback, tabs, tree, dockHost);

    function reveal(container, target) {
      if (!target || !container.clientWidth) return;
      const box = container.getBoundingClientRect(), item = target.getBoundingClientRect();
      if (item.left < box.left) container.scrollLeft += item.left - box.left - 10;
      else if (item.right > box.right) container.scrollLeft += item.right - box.right + 10;
    }
    function alignBoard() {
      tabs.classList.toggle("needed", tree.scrollWidth > tree.clientWidth + 1);
      reveal(tabs, tabs.querySelector('[aria-pressed="true"]'));
      reveal(tree, tree.querySelector(".current-column"));
    }
    function chooseStage(id) {
      stageId = id;
      for (const column of tree.children) column.classList.toggle("current-column", column.dataset.stage === id);
      for (const tab of tabs.children) tab.setAttribute("aria-pressed", String(tab.dataset.column === id));
      alignBoard();
      updateAddress();
    }
    resizeDetail = () => {
      expand.hidden = !description.classList.contains("expanded") && description.scrollHeight <= description.clientHeight + 1;
      alignBoard();
    };
    resizeDetail();

    const hierarchyPath = "/tasks/" + encodeURIComponent(task.id) + "/hierarchy";
    let hierarchy, groups = [], signature, requestNumber = 0, approvalView = "hierarchy";
    const live = () => tree.isConnected;
    let summaryKey, config, lastSnapshot;
    function drawSummary(run){
      const key=JSON.stringify([selected.status,selected.phase,selected.story_id,selected.phase_passes,
        run?.run_id,run?.pending_control,run?.decision?.kind,run?.stories?.length,signature]);
      if (summaryKey===key) return;
      summaryKey=key;
      const active=selected.status==="running";
      const waiting=selected.status==="waiting";
      const hasControl=run && Object.hasOwn(run,"pending_control");
      status.dataset.state=selected.status || "backlog";
      status.replaceChildren(icon(active?"activity":waiting?"clock-3":selected.status==="done"?"circle-check":"circle"),taskStatus(selected));
      const stories=groups.flatMap(g=>g.stories);
      const done=stories.filter(s=>s.stage[0]==="done").length;
      overall.replaceChildren();
      if(stories.length) {
        const meter=el("progress");
        meter.max=stories.length;
        meter.value=done;
        meter.setAttribute("aria-label","Завершено Story");
        overall.append("Готово "+done+" из "+stories.length,meter);
      }
      section.querySelector(".board-action")?.remove();
      const pause=active && hasControl && !demo;
      const action=btn(pause?"Пауза":waiting?"К решению":run?"К запуску":"Настроить запуск",async()=>{
        if (!pause) return openTask(task,"graph",waiting?{focus:"decision"}:{});
        await api("/runs/"+encodeURIComponent(run.run_id)+"/control",{action:"pause"});
        lastSnapshot=null;
        await refresh();
      },"board-action");
      action.prepend(icon(pause?"pause":waiting?"clock-3":"play"));
      if(pause && (run.pending_control || run.phase==="complete")) {
        action.disabled=true;
        action.textContent=run.pending_control==="pause"?"Пауза запрошена":"Завершение";
      }
      section.append(action);
      const dock=phaseDock({el,btn,collapsed:dockCollapsed,onToggle:value=>{dockCollapsed=value;},open:phase=>openTask(task,"graph",phase?{phase,focus:"phase"}:{})},
        run?.config || config,run,selected,stories);
      dockHost.replaceChildren(dock);
    }
    function focusCard(key) {
      const card = Array.from(tree.querySelectorAll("[data-card-key]")).find(node => node.dataset.cardKey === key);
      if (card) chooseStage(card.parentElement.dataset.stage);
      (card || details).focus();
    }
    function openDetails(target, kind) {
      quick.open=false;
      detailKind = kind;
      detailId = target.snapshot?.id ?? groups[target.epicIndex]?.stories[target.storyIndex]?.id
        ?? groups[target.epicIndex]?.id ?? "task";
      updateAddress();
      openWorkspaceDetails(detail, task, hierarchy, groups, target, {el, btn, field,
        save: async (epics, revision) => {
          try {
            await api(hierarchyPath, {action: "save", revision, epics});
          } finally {
            await loadDetail();
          }
        },
        openApproval: () => openTask(task, approvalView),
        restoreFocus: id => {
          if (live()) {
            detailId = null;
            updateAddress();
          }
          if (live() && (kind || document.activeElement === document.body)) {
            focusCard(id === undefined ? undefined : kind + ":" + id);
          }
        },
      });
    }
    function cardButton(kind, node, label, target) {
      const card = el("button", undefined, "workspace-story-card");
      if (kind === "epic") card.classList.add("workspace-epic-card");
      card.type = "button";
      card.setAttribute("aria-label", label);
      card.dataset.cardKey = kind + ":" + node.id;
      card.onclick = () => openDetails(target, kind);
      return card;
    }
    function storyCard(story, group, epicIndex, storyIndex) {
      const target = group.ungrouped ? {snapshot: story} : {epicIndex, storyIndex};
      const card = cardButton(group.ungrouped ? "snapshot" : "story", story, "Story " + story.id + " · " + story.title, target);
      const meta = el("div", undefined, "workspace-card-meta");
      const key=el("span",story.id || "Без ID");
      key.prepend(icon("bookmark"));
      meta.append(key);
      if(group.id) meta.append(el("span",group.id,"card-parent"));
      if(!byPhase && !["done","backlog"].includes(story.stage[0])) {
        const badge=el("span",story.stage[1],"card-phase");
        if(selected.status==="running" && (selected.story_id===story.id || demo && story.stage[0]==="build")) badge.prepend(icon("activity"));
        meta.append(badge);
      }
      card.append(meta, el("strong", story.title || "Без названия"));
      card.append(progress(story.stage[2], story.id));
      return card;
    }
    function epicCard(group, epicIndex) {
      const card = cardButton("epic", group, "Epic " + group.id + " · " + group.title, {epicIndex});
      const meta = el("div", undefined, "workspace-card-meta");
      const key = el("span");
      key.append(icon("layers"), group.id || "Без ID");
      meta.append(key);
      const count = el("small", group.stories.length + " Story", "workspace-epic-count");
      card.append(meta, el("strong", group.title || "Без названия"));
      if (byPhase) card.append(count); else meta.append(count);
      card.append(progress(group.progress, group.id));
      return card;
    }
    function drawBoard(hadCards) {
      tree.className = "workspace-kanban";
      tree.dataset.group=byPhase?"phase":"status";
      const cards = [];
      for (const [index, group] of groups.entries()) {
        if (!group.ungrouped) cards.push({epic:group.id,kind:"epic",stage: byPhase ? group.stage[0] : group.statusColumn, node: epicCard(group, index)});
      }
      for (const [index, group] of groups.entries()) {
        group.stories.forEach((story, storyIndex) => {
          cards.push({epic:group.id,kind:"story",stage: story.stage[0], node: storyCard(story, group, index, storyIndex)});
        });
      }
      const columns=byPhase?allStages:statusStages;
      const visible=cards.filter(c=>filterId==="all" || filterId===c.kind || filterId==="epic:"+c.epic);
      if(!byPhase) for(const card of visible) card.stage=statusStage(card.stage);
      for (const [id, name] of columns) {
        const entries = visible.filter(card => card.stage === id);
        if (prepareStages.some(([stage]) => stage === id) && !entries.length) continue;
        const column = el("section", undefined, "workspace-kanban-column");
        column.dataset.stage = id;
        column.setAttribute("aria-label", "Колонка " + name);
        const header = el("header");
        const title=el("strong",name);
        title.prepend(icon(({backlog:"circle-dashed",build:"circle-dot",review:"circle-ellipsis",done:"circle-check"})[statusStage(id)]));
        header.append(title, el("span", entries.length));
        const tab = btn(name + " " + entries.length, () => chooseStage(id));
        tab.dataset.column = id;
        tabs.append(tab);
        column.append(header, ...entries.map(card => card.node));
        if (!entries.length) column.append(el("div", "Нет карточек", "workspace-column-empty"));
        tree.append(column);
      }
      const populated = columns.map(([id]) => id).filter(id => visible.some(card => card.stage === id));
      const preferred = [byPhase?selected.phase:statusStage(selected.phase), "build", populated[0]].find(id => populated.includes(id)) || "backlog";
      const previous = [...tabs.children].some(tab => tab.dataset.column === stageId);
      chooseStage(previous && (!hadCards || populated.includes(stageId)) ? stageId : preferred);
    }
    function draw() {
      if (!hierarchy) return;
      const hadCards = Boolean(tree.querySelector(".current-column .workspace-story-card"));
      const focus = tree.contains(document.activeElement) && document.activeElement.dataset.cardKey;
      const focusedTab = tabs.contains(document.activeElement) && document.activeElement.dataset.column;
      tree.replaceChildren();
      tabs.replaceChildren();
      const realEpics = groups.filter(group => !group.ungrouped);
      filterSelect.replaceChildren(new Option("Все карточки","all"),new Option("Только Epic","epic"),
        new Option("Только Story","story"),...realEpics.map(g=>new Option(g.id+" · "+g.title,"epic:"+g.id)));
      filterSelect.value=filterId;
      if(!filterSelect.value) filterSelect.value=filterId="all";
      filterSelect.parentElement.classList.toggle("filtered",filterId!=="all");
      filterSelect.parentElement.title=filterSelect.selectedOptions[0].textContent;
      hint.textContent = (hierarchy.draft !== null ? "Черновик · " : "")
        + realEpics.length + " Epic · " + groups.reduce((count, group) => count + group.stories.length, 0) + " Story";
      details.disabled = addEpic.disabled = false;
      addStory.disabled = !realEpics.length;
      if (groups.length) {
        drawBoard(hadCards);
      } else {
        stageId = null;
        updateAddress();
        tree.className = "workspace-empty";
        tree.append(el("h3", "Разложите задачу на Epic"), el("p", "Добавьте первый Epic, чтобы создать Story."),
          btn("Создать Epic", () => openDetails({add: "epic"}), "primary"));
      }
      if (focus) focusCard(focus);
      if (focusedTab) tabs.querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
    }
    async function loadDetail() {
      if (!live()) return;
      const request = ++requestNumber;
      const currentTask = selected;
      const runPath = currentTask.run_id && "/runs/" + encodeURIComponent(currentTask.run_id);
      try {
        const reuse=lastSnapshot && lastSnapshot.run_id===currentTask.run_id &&
          lastSnapshot.revision===currentTask.revision && currentTask.status!=="running";
        const [data, run] = await Promise.all([api(hierarchyPath), runPath ? (reuse ? lastSnapshot : api(runPath)) : null]);
        if (!live() || request !== requestNumber) return;
        lastSnapshot=run;
        feedback.replaceChildren();
        hierarchy = data;
        approvalView = ["manual_hierarchy", "hierarchy"].includes(run?.decision?.kind) ? "monitor" : "hierarchy";
        const next = taskGroups(data, run, currentTask.story_phases);
        const key = JSON.stringify([data.revision, next, selected.story_id, selected.status]);
        if (signature !== key) {
          groups = next;
          signature = key;
          draw();
          if (detailId && !detail.querySelector("dialog")) {
            if (!detailKind && detailId === "task") openDetails({});
            else {
              const target = Array.from(tree.querySelectorAll("[data-card-key]"))
                .find(card => detailKind ? card.dataset.cardKey === detailKind + ":" + detailId
                  : card.dataset.cardKey.slice(card.dataset.cardKey.indexOf(":") + 1) === detailId);
              if (target) {
                if (phone.matches) chooseStage(target.parentElement.dataset.stage);
                target.click();
              }
              else { detailId = null; updateAddress(); }
            }
          }
        }
        if (!run && !config) {
          config=await api("/tasks/"+encodeURIComponent(task.id)+"/config");
          if(!live() || request!==requestNumber) return;
        }
        drawSummary(run);
      } catch (error) {
        if (live() && request === requestNumber) {
          if (!hierarchy) tree.replaceChildren();
          feedback.replaceChildren(el("span", error.message), btn("Повторить загрузку", loadDetail));
        }
      }
    }
    refreshDetail = loadDetail;
    draw();
    loadDetail();
  }
  function filter(preferredId) {
    const query = search.value.trim().toLocaleLowerCase();
    const matches = tasks.filter(task => (task.id + " " + task.prompt).toLocaleLowerCase().includes(query));
    const next = matches.find(task => task.id === preferredId) || matches[0];
    indexTasks(project.id,tasks);
    groupTasks(items,matches,task=>{
      const select = sideTask(task,task===next,()=>{
        if(selected?.id!==task.id) selection(task);
        closeDrawer();
        updateAddress();
        window.scrollTo(0,0);
      },{el,btn},true);
      return select;
    },{el,btn,selected:next?.id,project,open:openFactoryBoard,tools:openFactoryTools});
    if(!matches.length) items.append(el("small",tasks.length?"Ничего не найдено":"Пока нет задач","muted"));
    if (next?.id !== selected?.id || !detail.firstChild) selection(next);
    else selected = next;
  }
  search.oninput = () => { filter(selected?.id); updateAddress(); };
  filter(state.get("t"));
  if (root.isConnected) updateAddress();
  const refreshError = el("p", undefined, "muted");
  refreshError.setAttribute("role", "status");
  refreshError.hidden = true;
  root.prepend(refreshError);
  let timer, disposed = false;
  async function refresh() {
    clearTimeout(timer);
    try {
      const next = await loadTasks();
      if (disposed) return;
      refreshError.hidden = true;
      if (JSON.stringify(tasks) !== JSON.stringify(next)) {
        const focus = items.contains(document.activeElement) ? document.activeElement : null;
        tasks = next;
        updateMetrics();
        filter(selected?.id);
        if (focus?.dataset.id) {
          Array.from(items.querySelectorAll("button")).find(b => b.className === focus.className && b.dataset.id === focus.dataset.id)?.focus({preventScroll:true});
        }
      }
      await refreshDetail?.();
    } catch (error) {
      refreshError.textContent = "Не удалось обновить состояния задач. " + error.message;
      refreshError.hidden = false;
    } finally {
      if (!disposed) timer = setTimeout(refresh, 3500);
    }
  }
  timer = setTimeout(refresh, 3500);
  return () => { disposed = true; clearTimeout(timer); observer.disconnect(); stats.remove(); };
}
