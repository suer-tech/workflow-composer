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

export async function mountProjectWorkspace(root, project, {el, btn, api, openTask, openBoard, createTask, onSelect, dialog, field}) {
  const loadTasks = () => api("/projects/" + encodeURIComponent(project.id) + "/workspace");
  let tasks = await loadTasks();
  const state = new URLSearchParams(location.hash.slice(1));
  let selected, refreshDetail;
  let view = state.get("view") === "kanban" ? "kanban" : "hierarchy";
  let kind = state.get("kind") === "epics" ? "epics" : "stories";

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
  list.append(listHeading, search, items, appendTask, btn("Доска задач", openBoard, "workspace-board-link"));
  layout.append(list, detail);
  root.append(layout);

  function updateAddress() {
    const params = new URLSearchParams({p: project.id, v: "tasks"});
    if (selected) params.set("t", selected.id);
    if (search.value) params.set("q", search.value);
    params.set("view", view);
    if (view === "kanban") params.set("kind", kind);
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
    const tabs = el("div", undefined, "workspace-tabs");
    const hierarchyTab = btn("Иерархия", () => switchView("hierarchy"));
    const kanbanTab = btn("Канбан", () => switchView("kanban"));
    tabs.append(hierarchyTab, kanbanTab);
    toolbar.append(tabs, btn("Редактировать иерархию", () => openTask(task, "hierarchy")));
    if (task.run_id) toolbar.append(btn("Открыть запуск", () => openTask(task, "monitor")));

    const actions = el("div", undefined, "workspace-entry-actions");
    const addEpic = btn("+ Эпик", () => addNode(false));
    const addStory = btn("+ Стори", () => addNode(true));
    addEpic.disabled = addStory.disabled = true;
    actions.append(addEpic, addStory);
    toolbar.append(actions);
    const options = el("div", undefined, "workspace-board-options");
    const storiesButton = btn("Стори", () => switchKind("stories"));
    const epicsButton = btn("Эпики", () => switchKind("epics"));
    options.append(storiesButton, epicsButton, el("small", "Этапы стори обновляются по событиям запуска."));
    const hint = el("small", undefined, "workspace-tree-summary");
    const feedback = el("div", undefined, "workspace-data-error");
    feedback.setAttribute("role", "status");
    const tree = el("div", undefined, "epic-hierarchy");
    tree.append(el("p", "Загрузка иерархии…", "muted"));
    detail.append(toolbar, options, hint, feedback, tree);

    const hierarchyPath = "/tasks/" + encodeURIComponent(task.id) + "/hierarchy";
    const runPath = task.run_id && "/runs/" + encodeURIComponent(task.run_id);
    let hierarchy, groups = [], loading = false, signature;
    const live = () => tree.isConnected;
    function storyCard(story, group) {
      const card = el("article", undefined, "workspace-story-card");
      const meta = el("div", undefined, "workspace-card-meta");
      meta.append(el("span", story.id || "Стори"), el("span", group.id));
      card.append(meta, el("strong", story.title || "Без названия"));
      if (story.description && story.description !== story.title) card.append(el("p", story.description));
      if (story.branch) card.append(el("small", "Ветка задачи · " + story.branch));
      card.append(progress(story.stage[2], story.id), el("small", [story.stage[1], story.status].filter(Boolean).join(" · ")));
      return card;
    }
    function epicCard(group) {
      const card = el("article", undefined, "workspace-story-card workspace-epic-card");
      const finished = group.stories.filter(s => s.stage[0] === "done").length;
      card.append(el("small", group.id || "Эпик"), el("strong", group.title || "Без названия"),
        el("p", finished + " / " + group.stories.length + " стори завершено"), progress(group.progress, group.id));
      card.append(btn("Показать стори", () => switchView("hierarchy", group)));
      return card;
    }
    function drawHierarchy() {
      tree.className = "epic-hierarchy";
      for (const group of groups) {
        const section = el("section", undefined, "hierarchy-epic"), header = el("header");
        const heading = el("div");
        heading.append(el("span", group.id || (group.ungrouped ? "Запуск" : "Эпик"), "eyebrow"),
          el("h4", group.title || "Без названия"));
        header.append(heading, el("small", "Стори: " + group.stories.length), progress(group.progress, group.id || group.title));
        if (!group.ungrouped) {
          const add = btn("+", () => addNode(true, group));
          add.setAttribute("aria-label", "Добавить стори в " + (group.id || group.title));
          header.append(add);
        }
        section.append(header);
        if (group.description) section.append(el("p", group.description));
        const stories = el("div", undefined, "hierarchy-stories");
        for (const story of group.stories) stories.append(storyCard(story, group));
        if (!group.stories.length) stories.append(el("p", "Стори пока нет.", "muted"));
        section.append(stories);
        tree.append(section);
      }
    }
    function drawBoard() {
      tree.className = "workspace-kanban";
      const cards = kind === "stories"
        ? groups.flatMap(group => group.stories.map(story => ({stage: story.stage[0], node: storyCard(story, group)})))
        : groups.filter(group => !group.ungrouped).map(group => ({stage: group.stage[0], node: epicCard(group)}));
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
      hierarchyTab.setAttribute("aria-pressed", String(view === "hierarchy"));
      kanbanTab.setAttribute("aria-pressed", String(view === "kanban"));
      storiesButton.setAttribute("aria-pressed", String(kind === "stories"));
      epicsButton.setAttribute("aria-pressed", String(kind === "epics"));
      options.hidden = view !== "kanban";
      if (!hierarchy) return;
      tree.replaceChildren();
      const realEpics = groups.filter(group => !group.ungrouped);
      hint.textContent = (hierarchy.draft !== null ? "Черновик · " : "")
        + "Эпики: " + realEpics.length + " · Стори: " + groups.reduce((count, group) => count + group.stories.length, 0);
      addEpic.disabled = false;
      addStory.disabled = !realEpics.length;
      if (view === "kanban") drawBoard();
      else if (groups.length) drawHierarchy();
      else {
        tree.className = "epic-hierarchy";
        const empty = el("div", undefined, "workspace-empty");
        empty.append(el("h3", "Разложите задачу на эпики"), el("p", "Добавьте эпики и стори или запросите разбиение у агента."),
          btn("Создать эпик", () => addNode(false), "primary"));
        tree.append(empty);
      }
    }
    function switchView(value, group) {
      view = value;
      updateAddress();
      draw();
      if (group) tree.children[groups.indexOf(group)]?.scrollIntoView({block: "nearest"});
    }
    function switchKind(value) {
      kind = value;
      updateAddress();
      draw();
    }
    function addNode(story, preferredGroup) {
      const source = structuredClone(hierarchy.draft ?? hierarchy.accepted);
      const revision = hierarchy.revision;
      const name = field("Название", "text", {required: true});
      const nodes = [name.wrap];
      const used = new Set(source.flatMap(epic => [epic.id, ...epic.stories.map(entry => entry.id)]));
      let number = 1;
      const prefix = story ? "STR-" : "EPIC-";
      while (used.has(prefix + String(number).padStart(2, "0"))) number++;
      const id = field("ID", "text", {required: true, value: prefix + String(number).padStart(2, "0")});
      nodes.push(id.wrap);
      let parent;
      if (story) {
        parent = field("Эпик новой стори", "select", {items: source.map((epic, i) => [String(i), [epic.id, epic.title].filter(Boolean).join(" · ") || "Без названия"])});
        if (preferredGroup) parent.input.value = String(groups.indexOf(preferredGroup));
        nodes.push(parent.wrap);
      }
      dialog(story ? "Новая стори" : "Новый эпик", nodes, "Сохранить черновик", async () => {
        const node = {id: id.input.value.trim(), title: name.input.value.trim(), description: ""};
        if (!node.id || !node.title) throw new Error("Заполните ID и название.");
        if (used.has(node.id)) throw new Error("Такой ID уже есть в иерархии.");
        const epics = structuredClone(source);
        if (story) epics[Number(parent.input.value)].stories.push(node);
        else epics.push({...node, stories: []});
        await api(hierarchyPath, {action: "save", revision, epics});
        return () => live() && loadDetail();
      });
    }
    async function loadDetail() {
      if (loading || !live()) return;
      loading = true;
      try {
        const [data, run] = await Promise.all([api(hierarchyPath), runPath ? api(runPath) : null]);
        if (!live()) return;
        feedback.replaceChildren();
        hierarchy = data;
        const next = taskGroups(data, run, selected.story_phases);
        const key = JSON.stringify([data.revision, next]);
        if (signature !== key) {
          groups = next;
          signature = key;
          draw();
        }
      } catch (error) {
        if (live()) {
          if (!hierarchy) tree.replaceChildren();
          feedback.replaceChildren(el("span", error.message), btn("Повторить загрузку", loadDetail));
        }
      } finally {
        loading = false;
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
    if (next?.id !== selected?.id || next?.run_id !== selected?.run_id || !detail.firstChild) selection(next);
    else selected = next;
  }
  search.oninput = () => { filter(selected?.id); updateAddress(); };
  filter(state.get("t"));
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
