import {icon} from "./shell.js";
import {openWorkspaceDetails} from "./workspace-details.js";
import {readableText} from "./workspace-description.js";

const statuses = {
  running: "В работе", waiting: "Ожидает решения", done: "Завершена", failed: "Ошибка", stopped: "Остановлена",
};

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
  }
  return groups;
}

export async function mountProjectWorkspace(root, project, {el, btn, api, openTask, createTask, onSelect, field}) {
  const loadTasks = () => api("/projects/" + encodeURIComponent(project.id) + "/workspace");
  let tasks = await loadTasks();
  const state = new URLSearchParams(location.hash.slice(1));
  let detailId = state.get("detail");
  let detailKind = state.get("kind");
  let selected, refreshDetail, resizeDetail;
  let stageId = state.get("stage");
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
  root.append(intro);
  if (!project.available) {
    root.append(el("p", "Папка проекта недоступна. Восстановите её по указанному пути, чтобы запускать задачи.", "path-warning"));
  } else if (project.git_error) {
    root.append(el("p", "Ошибка чтения Git: " + project.git_error, "path-warning"));
  }

  const layout = el("div", undefined, "project-layout");
  const list = el("section", undefined, "project-tasks"), detail = el("section", undefined, "project-detail");
  detail.setAttribute("aria-label", "Обзор задачи");
  const listHeading = el("div", undefined, "project-section-title");
  const add = btn("+", createTask, "project-add");
  add.setAttribute("aria-label", "Новая задача");
  add.title = "Новая задача";
  listHeading.append(el("h2", "Задачи"), add);
  const search = el("input", undefined, "search");
  search.type = "search";
  search.placeholder = "Поиск по задачам";
  search.setAttribute("aria-label", "Поиск по ID или постановке");
  search.value = state.get("q") || "";
  const items = el("div", undefined, "project-task-list");
  list.append(listHeading, search, items);
  const picker = el("div", undefined, "mobile-picker");
  const toggle = btn("", () => {
    showTasks(!list.classList.contains("expanded"));
    if (list.classList.contains("expanded")) search.focus();
  });
  const position = el("span");
  list.id = "task-list";
  toggle.setAttribute("aria-controls", list.id);
  toggle.setAttribute("aria-expanded", "false");
  picker.append(toggle, position);
  layout.append(picker, list, detail);
  root.append(layout);
  function updatePicker(task) {
    toggle.textContent = "☰　" + (task?.id || "Задачи") + "　⌄";
    toggle.setAttribute("aria-label", "Список задач" + (task ? " · " + task.id : ""));
    position.textContent = task ? "Задача " + (tasks.indexOf(task) + 1) + " из " + tasks.length : "Задачи · " + tasks.length;
  }
  function showTasks(open) {
    list.classList.toggle("expanded", open);
    toggle.setAttribute("aria-expanded", String(open));
    if (!open && phone.matches) toggle.focus();
  }
  list.onkeydown = event => {
    if (event.key === "Escape" && phone.matches) showTasks(false);
  };
  const observer = new ResizeObserver(() => resizeDetail?.());
  observer.observe(detail);

  function updateAddress() {
    const params = new URLSearchParams({p: project.id, v: "tasks"});
    if (selected) params.set("t", selected.id);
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
    if ((selected?.id ?? state.get("t")) !== task?.id) detailId = stageId = null;
    selected = task;
    refreshDetail = resizeDetail = null;
    if (task && root.isConnected) onSelect(task);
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
    label.append(el("div", task.id, "eyebrow"), el("h2", first || task.id));
    const raw = rest.join("\n").trim();
    const description = el("p", raw, "task-description");
    const expand = btn("Показать полностью", () => {
      const open = description.classList.toggle("expanded");
      description.textContent = open ? readableText(raw) : raw;
      expand.setAttribute("aria-expanded", String(open));
      expand.textContent = open ? "Свернуть" : "Показать полностью";
    }, "expand-description");
    expand.setAttribute("aria-expanded", "false");
    if (description.textContent) label.append(description, expand);
    const consoleButton = btn("Открыть пульт →", () => openTask(task, "graph"), "primary");
    section.append(label, consoleButton);
    detail.append(section);
    const toolbar = el("div", undefined, "workspace-toolbar");
    const details = btn("Детали задачи", () => openDetails({}));
    details.disabled = true;
    toolbar.append(details);
    const addEpic = btn("+ Epic", () => openDetails({add: "epic"}));
    const addStory = btn("+ Story", () => openDetails({add: "story", epicIndex: 0}));
    addEpic.disabled = addStory.disabled = true;
    toolbar.append(addEpic, addStory);
    const hint = el("small", undefined, "workspace-tree-summary");
    toolbar.prepend(hint);
    const feedback = el("div", undefined, "workspace-data-error");
    feedback.setAttribute("role", "status");
    const tree = el("div");
    tree.append(el("p", "Загрузка иерархии…", "muted"));
    const tabs = el("div", undefined, "phase-tabs");
    tabs.setAttribute("role", "group");
    tabs.setAttribute("aria-label", "Фазы задачи");
    detail.append(toolbar, feedback, tabs, tree);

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
    let detailWidth = 0;
    resizeDetail = () => {
      if (detail.clientWidth === detailWidth && phone.matches === (consoleButton.parentElement === toolbar)) return;
      detailWidth = detail.clientWidth;
      if (phone.matches && consoleButton.parentElement !== toolbar) toolbar.prepend(consoleButton);
      if (!phone.matches && consoleButton.parentElement !== section) section.append(consoleButton);
      expand.hidden = !description.classList.contains("expanded") && description.scrollHeight <= description.clientHeight + 1;
      alignBoard();
    };
    resizeDetail();

    const hierarchyPath = "/tasks/" + encodeURIComponent(task.id) + "/hierarchy";
    let hierarchy, groups = [], signature, requestNumber = 0, approvalView = "hierarchy";
    const live = () => tree.isConnected;
    function focusCard(key) {
      const card = Array.from(tree.querySelectorAll("[data-card-key]")).find(node => node.dataset.cardKey === key);
      if (card) chooseStage(card.parentElement.dataset.stage);
      (card || details).focus();
    }
    function openDetails(target, kind) {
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
      meta.append(el("span", story.id || "Без ID"), el("span", group.id));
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
      card.append(meta, el("strong", group.title || "Без названия"),
        el("small", group.stories.length + " Story", "workspace-epic-count"),
        progress(group.progress, group.id));
      return card;
    }
    function drawBoard(hadCards) {
      tree.className = "workspace-kanban";
      const cards = [];
      for (const [index, group] of groups.entries()) {
        if (!group.ungrouped) cards.push({stage: group.stage[0], node: epicCard(group, index)});
      }
      for (const [index, group] of groups.entries()) {
        group.stories.forEach((story, storyIndex) => {
          cards.push({stage: story.stage[0], node: storyCard(story, group, index, storyIndex)});
        });
      }
      for (const [id, name] of allStages) {
        const entries = cards.filter(card => card.stage === id);
        if (prepareStages.some(([stage]) => stage === id) && !entries.length) continue;
        const column = el("section", undefined, "workspace-kanban-column");
        column.dataset.stage = id;
        column.setAttribute("aria-label", "Колонка " + name);
        const header = el("header");
        header.append(el("strong", name), el("span", entries.length));
        const tab = btn(name + " " + entries.length, () => chooseStage(id));
        tab.dataset.column = id;
        tabs.append(tab);
        column.append(header, ...entries.map(card => card.node));
        if (!entries.length) column.append(el("div", "Нет карточек", "workspace-column-empty"));
        tree.append(column);
      }
      const populated = allStages.map(([id]) => id).filter(id => cards.some(card => card.stage === id));
      const preferred = [selected.phase, "build", populated[0]].find(id => populated.includes(id));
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
        const [data, run] = await Promise.all([api(hierarchyPath), runPath ? api(runPath) : null]);
        if (!live() || request !== requestNumber) return;
        feedback.replaceChildren();
        hierarchy = data;
        approvalView = ["manual_hierarchy", "hierarchy"].includes(run?.decision?.kind) ? "monitor" : "hierarchy";
        const next = taskGroups(data, run, currentTask.story_phases);
        const key = JSON.stringify([data.revision, next]);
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
    updatePicker(next);
    items.replaceChildren();
    for (const task of matches) {
      const card = el("div", undefined, "project-task-card");
      const select = btn("", () => {
        selection(task);
        updatePicker(task);
        showTasks(false);
        updateAddress();
      }, "project-task-select");
      select.dataset.id = task.id;
      select.title = task.id;
      select.setAttribute("aria-pressed", String(task === next));
      const label = task.project_review && task.status === "done" ? "Ревью завершено" :
        task.planning_only && task.status === "done" ? "Планирование завершено" : statuses[task.status];
      const status = el("small", label || "Бэклог", "project-task-status");
      status.dataset.state = task.status || "backlog";
      select.append(el("small", task.id, "project-task-key"), el("strong", task.prompt.split("\n")[0]),
        progress(task.story_count ? task.progress_sum / task.story_count : 0, task.id), status);
      if (task.phase && task.phase !== "complete") {
        status.append(" · " + (stageById.get(task.phase)?.[1] || (task.phase === "approve" ? "Approve" : task.phase)));
      }
      card.append(select);
      items.append(card);
    }
    if (next?.id !== selected?.id || !detail.firstChild) selection(next);
    else selected = next;
  }
  search.oninput = () => { filter(selected?.id); updateAddress(); };
  filter(state.get("t"));
  if (root.isConnected) updateAddress();
  const refreshError = el("p", undefined, "muted");
  refreshError.setAttribute("role", "status");
  refreshError.hidden = true;
  intro.after(refreshError);
  let timer, disposed = false;
  async function refresh() {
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
  return () => { disposed = true; clearTimeout(timer); observer.disconnect(); };
}
