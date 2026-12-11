import {icon} from "./shell.js";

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
  const close = btn("", () => panel.close(), "icon-button");
  close.append(icon("x"));
  close.setAttribute("aria-label", "Закрыть детали");
  const caption = el("small"), titles = el("div", undefined, "workspace-dialog-title");
  titles.append(caption, heading);
  header.append(titles, close);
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
    const question = isEpic ? "Удалить Epic вместе со всеми его Story?" : "Удалить Story?";
    confirm.setAttribute("aria-label", question);
    const actions = el("footer");
    actions.append(btn("Отмена", () => confirm.close()), btn("Удалить", () => {
      confirm.close();
      const tree = structuredClone(epics);
      if (isEpic) tree.splice(epicIndex, 1);
      else tree[epicIndex].stories.splice(storyIndex, 1);
      return persist(tree, node);
    }, "workspace-danger"));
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

  function navigate(view) {
    if (pendingChanges?.()) {
      error.textContent = "Сохраните изменения или отмените редактирование.";
      return;
    }
    show(view);
  }
  function editButton(node, view) {
    const button = btn("", () => navigate(view), "icon-button");
    button.append(icon("pencil"));
    button.title = "Редактировать " + node.id;
    button.setAttribute("aria-label", button.title);
    return button;
  }

  function deleteButton(node, ei, si) {
    const button = btn("", () => confirmRemoval(node, ei, si), "icon-button workspace-danger");
    button.append(icon("trash-2"));
    button.title = "Удалить " + node.id;
    button.setAttribute("aria-label", button.title);
    return button;
  }
  function nodeMeta(node, isEpic = false) {
    const group = groups.find(entry => entry.id === node.id);
    const story = groups.flatMap(entry => entry.stories).find(entry => entry.id === node.id);
    const meta = el("div", undefined, "workspace-node-meta");
    meta.append(el("span", node.id, "workspace-node-id"));
    if (isEpic) meta.append(el("span", node.stories.length + " стори"));
    const value = isEpic ? group?.progress : story?.stage?.[2];
    if (value !== undefined) meta.append(el("span", Math.round(value) + "% выполнено", "workspace-node-progress"));
    return meta;
  }
  function show(view) {
    pendingChanges = null;
    body.replaceChildren();
    footer.replaceChildren();
    error.textContent = "";
    const {epicIndex, storyIndex, snapshot} = target;
    const epic = epics[epicIndex];
    const current = snapshot || (storyIndex === undefined ? epic : epic.stories[storyIndex]);
    const kind = snapshot || storyIndex !== undefined ? "Story" : "Epic";
    caption.textContent = current ? kind + " · " + current.id : task.id;
    heading.textContent = current?.title || task.prompt.split("\n")[0];
    if (snapshot) {
      body.append(el("p", snapshot.description || "Описание не добавлено."));
      return;
    }
    function renderStory(container, story, ei, si, standalone = false) {
      const row = el("div", undefined, "workspace-story-row");
      const desc = el("p", story.description || "Описание не добавлено.");
      if (!standalone) {
        const disclosure = el("details");
        const summary = el("summary");
        const copy = el("div", undefined, "workspace-story-copy");
        copy.append(nodeMeta(story), el("strong", story.title || "Без названия"));
        summary.append(icon("chevron-right"), copy);
        disclosure.append(summary, desc);
        row.append(disclosure);
      }
      const actions = el("div", undefined, "workspace-node-actions");
      actions.append(editButton(story, {epicIndex:ei, storyIndex:si, editing:true}), deleteButton(story, ei, si));
      row.append(actions);
      if (standalone) row.classList.add("standalone-story");
      container.append(row);
      if (view.editing && view.epicIndex === ei && view.storyIndex === si) {
        row.remove();
        editor(container, view);
      } else if (standalone) container.append(nodeMeta(story), desc);
    }
    if (storyIndex !== undefined) {
      renderStory(body, current, epicIndex, storyIndex, true);
      if (view.editing) body.querySelector("input")?.focus();
      return;
    }
    if (!view.editing && !view.add && epics.length) {
      const tools = el("div", undefined, "workspace-detail-tools");
      tools.append(el("span", epics.length + " эпика · " + epics.reduce((n, entry) => n + entry.stories.length, 0) + " стори"));
      const toggle = btn("Развернуть описания", () => {
        const open = toggle.getAttribute("aria-expanded") !== "true";
        for (const item of body.querySelectorAll("details")) item.open = open;
        toggle.setAttribute("aria-expanded", String(open));
        toggle.textContent = open ? "Свернуть описания" : "Развернуть описания";
      });
      toggle.setAttribute("aria-expanded", "false");
      tools.append(toggle); body.append(tools);
    }
    for (const [ei, entry] of epics.entries()) {
      if (epic && epic !== entry) continue;
      const section = el("section", undefined, "workspace-detail-group");
      const bar = el("header"), name = el("h3");
      name.append(icon("layers"), entry.title || "Без названия");
      const editingEpic = view.editing && view.epicIndex === ei && view.storyIndex === undefined;
      bar.append(name);
      if (!editingEpic) {
        const actions = el("div", undefined, "workspace-node-actions");
        actions.append(editButton(entry, {epicIndex:ei, editing:true}), deleteButton(entry, ei));
        bar.append(actions);
      }
      section.append(nodeMeta(entry, true), bar);
      if (editingEpic) editor(section, view);
      else section.append(el("p", entry.description || "Описание не добавлено."));
      const list = el("ul", undefined, "workspace-child-list");
      for (const [si, story] of entry.stories.entries()) {
        const row = el("li");
        renderStory(row, story, ei, si);
        list.append(row);
      }
      section.append(list);
      if (!(view.add === "story" && view.epicIndex === ei)) {
        section.append(btn("+ Story", () => navigate({add:"story", epicIndex:ei}), "workspace-add-story"));
      }
      if (!entry.stories.length) list.append(el("li", "Пока нет стори. Добавьте первую, чтобы начать декомпозицию.", "workspace-no-stories"));
      if (view.add === "story" && view.epicIndex === ei) editor(section, view);
      body.append(section);
    }
    if (!epic) {
      for (const story of snapshots) {
        const disclosure = el("details");
        disclosure.append(el("summary", story.title), el("p", story.description || "Снимок запуска"));
        body.append(disclosure);
      }
      if (view.add === "epic") editor(body, view);
      footer.append(btn("+ Epic", () => navigate({add:"epic"}), "primary"), btn("Редактор и утверждение", () => {
        if (pendingChanges?.()) {
          error.textContent = "Сохраните изменения или отмените редактирование.";
          return;
        }
        panel.close();
        return openApproval();
      }));
    }
    if (panel.open && (view.editing || view.add)) body.querySelector("input")?.focus();
  }

  let pendingChanges;
  function editor(container, {epicIndex, storyIndex, add}) {
    const isStory = add ? add === "story" : storyIndex !== undefined;
    const epic = epics[epicIndex];
    const node = add ? {id: nextId(isStory ? "STR-" : "EPIC-"), title:"", description:""}
      : isStory ? epic.stories[storyIndex] : epic;
    const form = el("form", undefined, "workspace-node-form");
    form.append(el("h4", (add ? "Новая " : "Редактирование · ") + (isStory ? "Story" : "Epic")));
    const title = field("Название", "text", {value: node.title, required: true});
    title.input.autofocus = true;
    const description = field("Описание", "textarea", {value: node.description || ""});
    const id = field("ID", "text", {value: node.id, required: true});
    form.append(title.wrap, id.wrap, description.wrap);
    let parent;
    if (add === "story") {
      parent = field("Epic новой Story", "select", {value: String(epicIndex ?? 0),
        items: epics.map((entry, index) => [String(index), [entry.id, entry.title].filter(Boolean).join(" · ") || "Без названия"])});
      form.append(parent.wrap);
    }
    container.append(form);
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
    pendingChanges = () => title.input.value !== node.title || id.input.value !== node.id
      || description.input.value !== (node.description || "");
    form.onsubmit = event => {
      event.preventDefault();
      if (!applyFields()) return;
      const tree = structuredClone(epics);
      if (add === "story") tree[Number(parent.input.value)].stories.push(node);
      if (add === "epic") tree.push({...node, stories: []});
      persist(tree);
    };
    const actions = el("div", undefined, "workspace-edit-actions");
    if (!add) actions.append(btn(isStory ? "Удалить Story" : "Удалить Epic", () => confirmRemoval(node, epicIndex, storyIndex), "workspace-danger"));
    actions.append(btn("Отмена", () => show({})), saveButton);
    container.append(actions);
  }

  show(target);
  panel.showModal();
}
