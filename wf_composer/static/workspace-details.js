/** A dialog edits one snapshot of the draft, independently of board polling. */
export function openWorkspaceDetails(host, task, hierarchy, groups, target, {el, btn, field, save, openApproval, restoreFocus}) {
  const epics = structuredClone(hierarchy.draft ?? hierarchy.accepted);
  const snapshots = groups.find(group => group.ungrouped)?.stories || [];
  const originEpic = epics[target.epicIndex];
  const originNode = target.snapshot ?? (target.storyIndex === undefined ? originEpic : originEpic.stories[target.storyIndex]);
  let focusId = originNode?.id;
  const panel = el("dialog", undefined, "workspace-details");
  const heading = el("h2");
  heading.id = "workspace-details-title";
  panel.setAttribute("aria-labelledby", heading.id);
  const header = el("header"), body = el("div", undefined, "workspace-details-body");
  const footer = el("footer"), error = el("p", undefined, "workspace-details-error");
  error.setAttribute("role", "alert");
  const close = btn("Закрыть", () => panel.close());
  close.setAttribute("aria-label", "Закрыть детали");
  header.append(heading, close);
  panel.append(header, body, error, footer);
  host.append(panel);
  panel.addEventListener("close", () => {
    panel.remove();
    restoreFocus(focusId);
  }, {once: true});
  let saving = false;
  panel.oncancel = event => { if (saving) event.preventDefault(); };

  async function persist(tree, removedNode) {
    if (saving) return;
    saving = true;
    body.inert = footer.inert = close.disabled = true;
    error.textContent = "";
    try {
      await save(tree, hierarchy.revision);
      if (originNode) focusId = originNode === removedNode ? undefined : originNode.id;
      panel.close();
    } catch (reason) {
      error.textContent = reason.status === 409
        ? "Иерархия изменилась. Откройте детали заново, чтобы увидеть актуальную версию."
        : reason.message;
    } finally {
      saving = body.inert = footer.inert = close.disabled = false;
    }
  }

  function confirmRemoval(node, epicIndex, storyIndex) {
    const isEpic = storyIndex === undefined;
    const confirm = el("dialog", undefined, "workspace-confirm");
    const question = isEpic ? "Удалить эпик вместе со всеми его стори?" : "Удалить стори?";
    confirm.setAttribute("aria-label", question);
    const actions = el("footer");
    actions.append(btn("Отмена", () => confirm.close()), btn("Удалить", () => {
      confirm.close();
      const tree = structuredClone(epics);
      if (isEpic) tree.splice(epicIndex, 1);
      else tree[epicIndex].stories.splice(storyIndex, 1);
      return persist(tree, node);
    }));
    confirm.append(el("h3", question), el("p", node.title || node.id), actions);
    panel.append(confirm);
    confirm.addEventListener("close", () => confirm.remove(), {once: true});
    confirm.showModal();
  }

  function usedIds() {
    const used = new Set(epics.flatMap(epic => [epic.id, ...epic.stories.map(s => s.id)]));
    for (const story of snapshots) used.add(story.id);
    return used;
  }

  function nextId(prefix) {
    const used = usedIds();
    let number = 1;
    while (used.has(prefix + String(number).padStart(2, "0"))) number++;
    return prefix + String(number).padStart(2, "0");
  }

  function nodeLink(node, next, navigate = show) {
    const row = el("div", undefined, "workspace-node-row");
    row.append(btn([node.id, node.title || "Без названия"].filter(Boolean).join(" · "), () => navigate(next)));
    if (node.description) row.append(el("p", node.description));
    return row;
  }

  function storyList(epic, epicIndex, navigate = show) {
    const list = el("ul", undefined, "workspace-child-list");
    for (const [storyIndex, story] of epic.stories.entries()) {
      const row = el("li");
      row.append(nodeLink(story, {epicIndex, storyIndex}, navigate));
      list.append(row);
    }
    return list;
  }

  function show(view) {
    body.replaceChildren();
    footer.replaceChildren();
    error.textContent = "";
    const {epicIndex, storyIndex, snapshot, add} = view;
    if (snapshot) {
      heading.textContent = snapshot.title || snapshot.id;
      body.append(el("small", snapshot.id + " · Снимок запуска"),
        el("p", snapshot.description || "Описание не добавлено."));
      return;
    }
    if (epicIndex === undefined && !add) {
      heading.textContent = "Детали задачи";
      const [title, ...description] = task.prompt.split("\n");
      body.append(el("small", task.id), el("h3", title), el("p", description.join("\n").trim()));
      for (const [index, epic] of epics.entries()) {
        const section = el("section", undefined, "workspace-detail-group");
        section.append(nodeLink(epic, {epicIndex: index}), storyList(epic, index),
          btn("+ Стори", () => show({add: "story", epicIndex: index})));
        body.append(section);
      }
      if (snapshots.length) {
        const section = el("section", undefined, "workspace-detail-group");
        section.append(el("h3", "Стори запуска без эпика"));
        for (const story of snapshots) section.append(nodeLink(story, {snapshot: story}));
        body.append(section);
      }
      footer.append(btn("+ Эпик", () => show({add: "epic"})), btn("Редактор и утверждение", () => {
        panel.close();
        return openApproval();
      }));
      return;
    }

    const isStory = add ? add === "story" : storyIndex !== undefined;
    const epic = epics[epicIndex];
    const node = add ? {id: nextId(isStory ? "STR-" : "EPIC-"), title: "", description: ""}
      : isStory ? epic.stories[storyIndex] : epic;
    heading.textContent = add ? (isStory ? "Новая стори" : "Новый эпик")
      : (isStory ? "Стори · " : "Эпик · ") + (node.id || node.title);
    const form = el("form");
    const title = field("Название", "text", {value: node.title, required: true});
    title.input.autofocus = true;
    const description = field("Описание", "textarea", {value: node.description || ""});
    const id = field("ID", "text", {value: node.id, required: true});
    form.append(title.wrap, description.wrap, id.wrap);
    let parent;
    if (add === "story") {
      parent = field("Эпик новой стори", "select", {value: String(epicIndex ?? 0),
        items: epics.map((entry, index) => [String(index), [entry.id, entry.title].filter(Boolean).join(" · ") || "Без названия"])});
      form.append(parent.wrap);
    }
    body.append(form);
    const saveButton = el("button", "Сохранить черновик", "primary");
    saveButton.type = "submit";
    form.id = "workspace-node-form";
    saveButton.setAttribute("form", form.id);
    function applyFields() {
      if (!form.reportValidity()) return false;
      const key = id.input.value.trim(), name = title.input.value.trim();
      if (!key || !name) {
        error.textContent = "Заполните ID и название.";
        return false;
      }
      if ((add || key !== node.id) && usedIds().has(key)) {
        error.textContent = "Такой ID уже есть в иерархии или снимке запуска.";
        return false;
      }
      Object.assign(node, {id: key, title: name, description: description.input.value});
      return true;
    }
    form.onsubmit = event => {
      event.preventDefault();
      if (!applyFields()) return;
      const tree = structuredClone(epics);
      if (add === "story") tree[Number(parent.input.value)].stories.push(node);
      if (add === "epic") tree.push({...node, stories: []});
      persist(tree);
    };
    if (!add) {
      footer.append(btn(isStory ? "Удалить стори" : "Удалить эпик", () => confirmRemoval(node, epicIndex, storyIndex)));
      if (!isStory) {
        const children = el("section", undefined, "workspace-detail-group");
        function visitChild(target) {
          const edited = title.input.value !== node.title || id.input.value !== node.id
            || description.input.value !== node.description;
          if (!edited || applyFields()) show(target);
        }
        children.append(el("h3", "Стори"), storyList(epic, epicIndex, visitChild),
          btn("+ Стори", () => visitChild({add: "story", epicIndex})));
        body.append(children);
      }
    }
    footer.append(saveButton);
    if (panel.open) title.input.focus();
  }

  show(target);
  panel.showModal();
}
