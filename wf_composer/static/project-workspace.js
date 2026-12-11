import {openWorkspaceDetails} from "./workspace-details.js";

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
  const runStories = new Set((run?.stories || []).map(s => s.id));
  const outside = (run?.stories || []).filter(s => !assigned.has(s.id));
  if (outside.length) groups.push({id: "", title: "Стори запуска без эпика", stories: outside, ungrouped: true});
  for (const group of groups) {
    group.stories = group.stories.map(story => {
      const current = run?.story_id === story.id && stageById.has(run.phase);
      const phase = Object.hasOwn(phases, story.id) ? phases[story.id] : "backlog";
      const stage = stageById.get(phase || "backlog");
      const status = current && run.decision?.kind === "manual_pause" ? "На паузе" : current && statuses[run.status];
      return {...story, stage, status, branch: runStories.has(story.id) ? run.git_branch : null};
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
  let selected, refreshDetail;
  root.className = "project-workspace";
  const intro = el("header", undefined, "project-intro");
  const title = el("div"), name = el("h1", project.name), cursor = el("span", "_");
  cursor.setAttribute("aria-hidden", "true");
  name.append(cursor);
  title.append(el("div", "Обзор проекта", "eyebrow"), name, el("p", project.path));
  intro.append(title);
  const metrics = ["Задачи", "Стори", "Выполнено"].map(label => {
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
  search.placeholder = "Поиск по ID или постановке";
  search.setAttribute("aria-label", search.placeholder);
  search.value = state.get("q") || "";
  const items = el("div", undefined, "project-task-list");
  const appendTask = btn("+ Добавить задачу", createTask, "add-task-button");
  list.append(listHeading, search, items, appendTask);
  layout.append(list, detail);
  root.append(layout);

  function updateAddress() {
    const params = new URLSearchParams({p: project.id, v: "tasks"});
    if (selected) params.set("t", selected.id);
    if (search.value) params.set("q", search.value);
    history.replaceState(null, "", "#" + params.toString());
  }

  function progress(value, name) {
    const meter = el("div", undefined, "workspace-progress");
    const label = el("div");
    label.append(el("span", "Выполнение"), el("b", Math.round(value) + "%"));
    const track = el("progress");
    track.max = 100;
    track.value = value;
    track.setAttribute("aria-label", "Прогресс " + name);
    meter.append(label, track);
    return meter;
  }

  function selection(task) {
    selected = task;
    refreshDetail = null;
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
    if (rest.join("\n").trim()) label.append(el("p", rest.join("\n").trim()));
    section.append(label, btn("Открыть пульт →", () => openTask(task, "graph"), "primary"));
    detail.append(section);
    const toolbar = el("div", undefined, "workspace-toolbar");
    const details = btn("Детали задачи", () => openDetails({}));
    const addEpic = btn("+ Эпик", () => openDetails({add: "epic"}));
    const addStory = btn("+ Стори", () => openDetails({add: "story"}));
    details.disabled = addEpic.disabled = addStory.disabled = true;
    const runLink = btn("Открыть запуск", () => openTask(task, "monitor"));
    runLink.hidden = !task.run_id;
    toolbar.append(details, addEpic, addStory, runLink);
    const hint = el("small", undefined, "workspace-tree-summary");
    const feedback = el("div", undefined, "workspace-data-error");
    feedback.setAttribute("role", "status");
    const tree = el("div");
    tree.append(el("p", "Загрузка иерархии…", "muted"));
    detail.append(toolbar, hint, feedback, tree);

    const hierarchyPath = "/tasks/" + encodeURIComponent(task.id) + "/hierarchy";
    let hierarchy, groups = [], signature, requestNumber = 0, approvalView = "hierarchy";
    const live = () => tree.isConnected;
    function focusCard(key) {
      const card = Array.from(tree.querySelectorAll("[data-card-key]")).find(node => node.dataset.cardKey === key);
      (card || details).focus();
    }
    function openDetails(target, kind) {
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
      const card = cardButton(group.ungrouped ? "snapshot" : "story", story, "Стори " + story.id + " · " + story.title, target);
      const meta = el("div", undefined, "workspace-card-meta");
      meta.append(el("span", story.id || "Стори"), el("span", group.id));
      card.append(meta, el("strong", story.title || "Без названия"));
      if (story.branch) {
        const branch = el("small", "Ветка задачи · " + story.branch, "workspace-story-branch");
        branch.title = story.branch;
        card.append(branch);
      }
      card.append(progress(story.stage[2], story.id), el("small", [story.stage[1], story.status].filter(Boolean).join(" · ")));
      return card;
    }
    function epicCard(group, epicIndex) {
      const card = cardButton("epic", group, "Эпик " + group.id + " · " + group.title, {epicIndex});
      const finished = group.stories.filter(s => s.stage[0] === "done").length;
      card.append(el("small", "Эпик · " + (group.id || "Без ID")), el("strong", group.title || "Без названия"),
        el("p", finished + " / " + group.stories.length + " стори завершено"), progress(group.progress, group.id));
      return card;
    }
    function drawBoard() {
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
        column.append(header, ...entries.map(card => card.node));
        if (!entries.length) column.append(el("div", "—", "workspace-column-empty"));
        tree.append(column);
      }
    }
    function draw() {
      if (!hierarchy) return;
      const focus = tree.contains(document.activeElement) && document.activeElement.dataset.cardKey;
      tree.replaceChildren();
      const realEpics = groups.filter(group => !group.ungrouped);
      hint.textContent = (hierarchy.draft !== null ? "Черновик · " : "")
        + "Эпики: " + realEpics.length + " · Стори: " + groups.reduce((count, group) => count + group.stories.length, 0);
      details.disabled = addEpic.disabled = false;
      addStory.disabled = !realEpics.length;
      if (groups.length) {
        drawBoard();
      } else {
        tree.className = "workspace-empty";
        tree.append(el("h3", "Разложите задачу на эпики"), el("p", "Добавьте первый эпик, чтобы создать стори."),
          btn("Создать эпик", () => openDetails({add: "epic"}), "primary"));
      }
      if (focus) focusCard(focus);
    }
    async function loadDetail() {
      if (!live()) return;
      const request = ++requestNumber;
      const currentTask = selected;
      const runPath = currentTask.run_id && "/runs/" + encodeURIComponent(currentTask.run_id);
      runLink.hidden = !runPath;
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
    items.replaceChildren();
    for (const task of matches) {
      const card = el("div", undefined, "project-task-card");
      const select = btn("", () => { selection(task); updateAddress(); }, "project-task-select");
      select.dataset.id = task.id;
      select.setAttribute("aria-pressed", String(task === next));
      const status = el("small", statuses[task.status] || "Бэклог", "project-task-status");
      status.dataset.state = task.status || "backlog";
      select.append(el("small", task.id, "project-task-key"), el("strong", task.prompt.split("\n")[0]),
        progress(task.story_count ? task.progress_sum / task.story_count : 0, task.id),
        el("small", "Эпики: " + task.epic_count + " · Стори: " + task.story_count), status);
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
  return () => { disposed = true; clearTimeout(timer); };
}
