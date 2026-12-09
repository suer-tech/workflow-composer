const PHASES = [
  ["enrich", "Enrich", "Бриф и контекст"], ["architect", "Architect", "Системный дизайн"],
  ["plan", "Plan", "Планирование"], ["test_first", "Test-First", "Тесты до кода"],
  ["build", "Build", "Реализация"], ["verify", "Verify", "Проверки"],
  ["review", "Review", "Ревью кода"], ["approve", "Approve", "Приёмка"],
];
const GATES = {off: "Без проверки", agent: "Агент", human: "Человек", hybrid: "Агент + человек"};
const APPROVE_GATES = {off: "Без заключений агентов", agent: "Заключение агента", human: "Человек", hybrid: "Заключение агента + человек"};
const dependants = new Set(["verify", "review", "approve"]);
const clone = value => structuredClone(value);
const idPath = value => encodeURIComponent(value);

function el(tag, content, className) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content != null) node.textContent = content;
  return node;
}
function button(title, action) {
  const node = el("button", title);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}
function group(title) {
  const node = el("fieldset");
  node.append(el("legend", title));
  return node;
}
function option(value, title) {
  const node = el("option", title);
  node.value = value;
  return node;
}
function field(parent, title, input) {
  const label = el("label", null, "graph-field");
  input.setAttribute("aria-label", title);
  const caption = el("span", title);
  if (input.type === "checkbox") label.append(input, caption);
  else label.append(caption, input);
  parent.append(label);
}
function inputFor(parent, object, key, title, options, changed) {
  const value = object[key];
  let input;
  if (options?.choices) {
    input = el("select");
    const choices = options.choices;
    for (const [v, label] of Object.entries(choices)) input.append(option(v, label));
    if (value != null && !Object.hasOwn(choices, value)) input.append(option(value, String(value)));
    input.value = value ?? "";
  } else if (typeof value === "boolean") {
    input = el("input");
    input.type = "checkbox";
    input.checked = value;
  } else if (typeof value === "number") {
    input = el("input");
    input.type = "number";
    input.step = "any";
    input.value = value;
  } else {
    input = el(options?.long ? "textarea" : "input");
    input.value = value ?? "";
  }
  input.addEventListener(input.tagName === "SELECT" || input.type === "checkbox" ? "change" : "input", () => {
    if (input.type === "number" && (input.value === "" || !Number.isFinite(input.valueAsNumber))) {
      input.setCustomValidity("Введите число");
      changed(false);
      return;
    }
    input.setCustomValidity("");
    object[key] = input.type === "checkbox" ? input.checked : input.type === "number" ? input.valueAsNumber : input.value || (options?.nullable ? null : "");
    changed(true);
  });
  field(parent, title, input);
  return input;
}
const labels = {
  depth: "Глубина брифинга", respondent: "Кто отвечает", code_research: "Исследовать код проекта",
  use_glossary: "Сверяться с глоссарием", use_kb: "Использовать базу знаний",
  enrichment: "Обогащение контекста", mermaid: "Создавать диаграммы Mermaid",
  engine: "Движок планирования", auto_slice: "Предлагать декомпозицию на эпики и стори",
  cfg: "Строить карту ветвлений (CFG)", browser_tool: "Доступ к браузеру",
  max_corrections: "Лимит исправлений Build", post_code: "Создавать тесты после реализации",
  language: "Язык команд проекта", checks: "Команды проверки", trigger: "Когда проводить ревью",
  roles: "Роли ревью", adversarial: "Перепроверять находки агентом Adversarial",
  clean_runs_required: "Чистых раундов подряд", threshold_verdict: "При превышении порога",
  thresholds: "Пороги качества", cyclomatic: "Цикломатическая сложность", cognitive: "Когнитивная сложность",
  duplication: "Дублирование, %", crap: "Индекс CRAP", condition: "Участие человека", triggers: "Условия эскалации",
  auto_commit: "Автокоммит после успешного завершения", report: "Формировать отчёт",
};
const choices = {
  depth: {short: "Короткий · 1–3 вопроса", medium: "Средний · 5–7 вопросов", edge_cases: "До разбора крайних случаев"},
  respondent: {human: "Человек", ai_panel: "AI-консилиум"},
  enrichment: {auto: "Автоматически", human_edit: "Черновик с правкой человеком"},
  engine: {"plan.md": "plan.md", bmad: "BMAD", openspec: "OpenSpec", speckit: "SpecKit", superpowers: "Superpowers"},
  trigger: {immediate: "После реализации", pre_commit: "Перед коммитом", manual: "Вручную"},
  threshold_verdict: {pass: "Продолжить", reject: "Вернуть на исправление"},
  condition: {always: "Всегда", any_trigger: "При срабатывании условия"},
  human_condition: {always: "Всегда", on_findings: "При замечаниях"},
};
const roles = {security: "Security", correctness: "Correctness", test_completeness: "Test Completeness", architecture_compliance: "Architecture Compliance"};
const lists = {
  roles, reviewers: {judge: "Судья", ...roles},
  triggers: {ddd_core: "Затронут DDD Core", security: "Подтверждена находка Security", contract: "Изменён внешний контракт"},
  checks: {test: "Тесты", lint: "Линтер", mutation: "Мутационные тесты", sast: "SAST", dast: "DAST", complexity: "Метрики сложности", coverage: "Покрытие"},
};
const presetNames = {fast: "Лёгкий · Fast Track", standard: "Средний · Standard SDD", deep: "Сложный · Deep Engineering"};

function listField(parent, object, key, title, source, onChange) {
  const box = group(title);
  const items = Object.assign(Object.create(null), source);
  for (const v of object[key]) if (!(v in items)) items[v] = v;
  for (const [v, caption] of Object.entries(items)) {
    const input = el("input");
    input.type = "checkbox";
    input.checked = object[key].includes(v);
    input.addEventListener("change", () => {
      object[key] = input.checked ? [...object[key], v] : object[key].filter(item => item !== v);
      onChange();
    });
    field(box, caption, input);
  }
  parent.append(box);
}

function modelChoices(models) {
  const result = {"": "Модель окружения"};
  const entries = Array.isArray(models) ? models : models?.models ?? [];
  for (const item of entries) {
    const id = typeof item === "string" ? item : item.id ?? item.slug ?? item.model;
    if (id) result[id] = typeof item === "string" ? item : item.display_name || id;
  }
  return result;
}

export function mountGraph(container, {task, config, api, onSave, projectId, run = null, models = []}) {
  let draft = clone(config);
  let currentRun = run;
  let returned = null;
  const repeated = new Set();
  const readOnly = Boolean(run);
  const taskId = typeof task === "string" ? task : task?.id;
  const path = "/tasks/" + idPath(taskId) + "/config";
  const projectPath = "/projects/" + idPath(projectId ?? task?.project_id);
  const templatePath = "/templates?project_id=" + idPath(projectId ?? task?.project_id);
  let selected = PHASES.some(([id]) => id === run?.phase) ? run.phase : "enrich";
  let tab = "phase";
  let revision = 0;
  let written = 0;
  let saving = null;
  let timer;
  let routerRevision = 0;
  let snapshotPrompts = null;
  let promptError = "";
  let pendingPrompts = new Map();
  let activeCatalog = modelChoices(models);
  const editor = el("section", null, "graph-editor");
  const toolbar = el("div", null, "graph-toolbar");
  const saveStatus = el("span", null, "graph-note");
  saveStatus.setAttribute("role", "status");
  const error = el("div");
  error.setAttribute("role", "alert");
  const layout = el("div", null, "graph-layout");
  const map = el("section", null, "graph-map");
  map.setAttribute("aria-label", "Карта фаз");
  const inspector = el("section", null, "graph-inspector");
  const extra = el("details", null, "graph-extra");
  const tools = el("details", null, "graph-extra");
  const list = el("ol");
  const recentTransition = el("p", null, "graph-note");
  recentTransition.hidden = true;
  map.append(el("h3", "Карта фаз"), recentTransition, list);
  layout.append(map, inspector);
  toolbar.append(el("h3", readOnly ? "Граф запуска" : "Граф задачи"), saveStatus);
  editor.append(toolbar, error);
  if (!readOnly) editor.append(tools);
  editor.append(layout, extra);
  container.replaceChildren(editor);

  const invalidField = () => editor.querySelector(".graph-inspector :is(input,textarea):invalid");
  const valid = () => !invalidField();
  function beforeUnload(event) {
    event.preventDefault();
    event.returnValue = "";
  }
  function schedule() {
    revision++;
    window.addEventListener("beforeunload", beforeUnload);
    error.textContent = "";
    saveStatus.textContent = "Сохранение…";
    clearTimeout(timer);
    timer = setTimeout(() => flush().catch(() => {}), 280);
  }
  async function flush() {
    clearTimeout(timer);
    if (readOnly) return;
    if (!valid()) {
      error.textContent = "Исправьте значение в инспекторе.";
      invalidField()?.reportValidity();
      throw Error(error.textContent);
    }
    if (saving) return saving;
    saving = (async () => {
      while (written < revision) {
        const version = revision;
        const submitted = clone(draft);
        const prompts = Array.from(pendingPrompts.entries());
        for (const [key, record] of prompts) {
          const saved = await api(projectPath + "/prompts", record);
          snapshotPrompts[record.phase] ??= {};
          snapshotPrompts[record.phase][record.role] = saved;
          if (pendingPrompts.get(key) === record) pendingPrompts.delete(key);
        }
        const saved = await api(path, {config: submitted});
        written = version;
        if (written === revision) onSave?.(clone(saved ?? submitted));
      }
      saveStatus.textContent = "Сохранено";
      window.removeEventListener("beforeunload", beforeUnload);
      error.textContent = "";
    })();
    try { await saving; }
    catch (e) {
      saveStatus.textContent = "Не сохранено";
      error.textContent = e.message;
      throw e;
    } finally { saving = null; }
  }

  function drawMap() {
    const focus = list.contains(document.activeElement) ? document.activeElement?.dataset.phase : null;
    list.replaceChildren();
    const enabledPhases = PHASES.filter(([id]) => draft.phases[id].enabled && (!dependants.has(id) || draft.phases.build.enabled));
    for (const [id, title, name] of PHASES) {
      const phase = draft.phases[id];
      const gatedByBuild = dependants.has(id) && !draft.phases.build.enabled;
      const enabled = phase.enabled && !gatedByBuild;
      const current = currentRun?.phase === id && ["running", "waiting"].includes(currentRun.status);
      const state = current ? currentRun.status : enabled ? "on" : "off";
      const caption = state === "running" ? "Выполняется" : state === "waiting" ? "Ожидает решения" :
        gatedByBuild ? "Пропуск · Build выключен" : enabled ? "Включена" : "Выключена";
      const btn = button("", () => {
        if (!valid()) { invalidField()?.reportValidity(); return; }
        selected = id;
        drawMap();
        drawInspector();
        if (window.matchMedia("(max-width: 850px)").matches) {
          inspector.tabIndex = -1;
          inspector.focus({preventScroll:true});
          inspector.scrollIntoView({block:"start"});
        }
      });
      btn.className = "graph-node";
      btn.dataset.phase = id;
      btn.dataset.state = state;
      btn.setAttribute("aria-pressed", String(selected === id));
      btn.append(el("strong", title + " · " + name), el("small", caption));
      if (enabled) {
        if (id === "plan") btn.append(el("small", "Движок · " + (choices.engine[phase.settings.engine] ?? phase.settings.engine)));
        if (id === "review") {
          btn.append(el("small", "Чистых раундов подряд · " + phase.settings.clean_runs_required));
          if (phase.settings.adversarial) btn.append(el("small", "Перепроверка · Adversarial"));
        }
        const gate = phase.gate;
        const judges = ["agent", "hybrid"].includes(gate.mode) ? " · " + gate.reviewers.join(", ") : "";
        if (id === "approve") {
          if (judges) btn.append(el("small", "Рекомендации" + judges));
          btn.append(el("small", "Общее решение человека · " + choices.condition[phase.settings.condition]));
        } else {
          btn.append(el("small", GATES[gate.mode] + judges));
          if (gate.mode !== "off") btn.append(el("small", "↺ " + title + " · лимит " + gate.max_retries));
        }
        if (["verify", "review"].includes(id)) btn.append(el("small", "↳ Build · лимит " + draft.phases.build.settings.max_corrections));
      }
      if (repeated.has(id)) btn.append(el("small", "↺ Повтор фазы в этом запуске", "graph-actual-repeat"));
      if (returned?.from[0] === id) {
        btn.append(el("small", "↩ Возврат в " + returned.to[1], "graph-actual-return"));
      }
      const li = el("li");
      li.append(btn);
      if (!enabled) li.className = "graph-skipped";
      const index = enabledPhases.findIndex(([phaseId]) => phaseId === id);
      const next = index >= 0 ? enabledPhases[index + 1] : null;
      if (next && PHASES.indexOf(next) > PHASES.findIndex(([phaseId]) => phaseId === id) + 1) {
        li.append(el("small", "↓ Далее · " + next[1], "graph-bypass"));
      }
      list.append(li);
      if (focus === id) btn.focus({preventScroll:true});
    }
  }
  function changed(ok = true) {
    if (ok) { schedule(); drawMap(); }
    else { clearTimeout(timer); saveStatus.textContent = "Нужно исправление"; }
  }
  function renderSettings(parent, object) {
    for (const [key, value] of Object.entries(object)) {
      const onChange = key === "roles" || key === "adversarial" ? () => { changed(); drawInspector(); } : changed;
      if (Array.isArray(value)) {
        listField(parent, object, key, labels[key] ?? key, lists[key], onChange);
      } else if (key === "thresholds") {
        const box = group(labels[key]);
        box.append(el("small", "Пустое поле отключает порог.", "graph-note"));
        for (const k of Object.keys(value)) {
          const input = el("input");
          input.type = "number"; input.step = "any"; input.min = "0";
          input.value = value[k] ?? "";
          if (k === "duplication") input.max = "100";
          input.addEventListener("input", () => {
            if (input.validity.valid) value[k] = input.value === "" ? null : input.valueAsNumber;
            changed(input.validity.valid);
          });
          field(box, labels[k] ?? k, input);
        }
        parent.append(box);
      } else {
        const input = inputFor(parent, object, key, labels[key] ?? key, {choices: choices[key]}, onChange);
        if (typeof value === "number") {
          input.min = key === "clean_runs_required" ? "1" : "0";
          input.step = "1";
        }
      }
    }
  }
  function reviewerName(role) {
    if (Object.hasOwn(lists.reviewers, role)) return lists.reviewers[role];
    return role === "adversarial" ? "Adversarial" : role;
  }
  function reviewerModel(parent, gate, role) {
    gate.reviewer_models ??= {};
    if (role in gate.reviewer_models && !Object.hasOwn(gate.reviewer_models, role)) {
      Object.defineProperty(gate.reviewer_models, role, {value: null, writable: true, enumerable: true});
    }
    inputFor(parent, gate.reviewer_models, role, "Модель · " + reviewerName(role),
      {choices:{...activeCatalog, "":"Наследовать общую модель"}, nullable:true}, changed);
  }
  function promptField(parent, role) {
    const currentPhase = selected;
    const reviewer = role.startsWith("reviewer:") ? role.slice("reviewer:".length) : null;
    const label = reviewer ? "Промпт · " + (reviewerName(reviewer)) :
      role === "executor" ? "Промпт исполнителя" : "Промпт ревьюера";
    const key = currentPhase + "/" + role;
    const record = snapshotPrompts?.[currentPhase]?.[role];
    if (!snapshotPrompts) {
      parent.append(el("small", promptError || (readOnly ? "Снимок инструкций недоступен." : "Загрузка инструкций…"), "graph-note"));
      return;
    }
    const input = el("textarea");
    input.value = pendingPrompts.get(key)?.text ?? record?.text ?? "";
    if (reviewer && !record) {
      input.placeholder = pendingPrompts.get(currentPhase + "/reviewer")?.text ||
        snapshotPrompts[currentPhase]?.reviewer?.text || "Общий промпт ревьюера";
    }
    const hint = el("small", null, "graph-note");
    hint.setAttribute("role", "status");
    input.addEventListener("input", () => {
      if (input.value.trim()) {
        pendingPrompts.set(key, {phase: currentPhase, role, text: input.value});
        hint.textContent = "";
      } else {
        pendingPrompts.delete(key);
        hint.textContent = "Пустая версия не сохраняется. При выходе из поля восстановится последняя сохранённая инструкция.";
      }
      schedule();
    });
    input.addEventListener("blur", () => {
      if (!input.value.trim()) input.value = snapshotPrompts?.[currentPhase]?.[role]?.text ?? "";
      hint.textContent = "";
    });
    field(parent, label, input);
    parent.append(hint);
    parent.append(el("small", readOnly ? "Инструкция на момент старта" :
      "Инструкция проекта для следующих запусков" + (record ? " · версия " + record.version : ""), "graph-note"));
  }

  function drawInspector() {
    const phase = draft.phases[selected];
    const gate = phase.gate;
    const title = PHASES.find(([id]) => id === selected)[1];
    inspector.replaceChildren(el("h3", title + " · Инспектор"));
    const back = button("К карте фаз", () => list.querySelector('[aria-pressed="true"]').focus());
    back.className = "graph-back";
    inspector.append(back);
    const tabs = el("div", null, "graph-tabs");
    for (const [id, caption] of [["phase", "Настройки фазы"], ["gate", "Проверка результата"]]) {
      const btn = button(caption, () => {
        if (!valid()) { invalidField()?.reportValidity(); return; }
        tab = id;
        drawInspector();
        inspector.querySelector('.graph-tabs [aria-pressed=true]').focus();
      });
      btn.setAttribute("aria-pressed", String(tab === id));
      tabs.append(btn);
    }
    const fields = group(tab === "phase" ? "Исполнение" : "Проверка на выходе");
    fields.disabled = readOnly;
    inspector.append(tabs, fields);
    if (tab === "phase") {
      inputFor(fields, phase, "enabled", "Фаза включена", {}, changed);
      inputFor(fields, phase, "model", "Модель исполнителя", {choices:activeCatalog, nullable:true}, changed);
      renderSettings(fields, phase.settings);
      promptField(fields, "executor");
      if (selected === "review") {
        promptField(fields, "reviewer");
        const participants = [...phase.settings.roles];
        if (phase.settings.adversarial) participants.push("adversarial");
        for (const role of participants) {
          reviewerModel(fields, gate, role);
          promptField(fields, "reviewer:" + role);
        }
      }
    } else {
      inputFor(fields, gate, "mode", "Режим проверки", {choices:selected === "approve" ? APPROVE_GATES : GATES}, () => { changed(); drawInspector(); });
      if (["agent", "hybrid"].includes(gate.mode)) {
        listField(fields, gate, "reviewers", "Ревьюеры", lists.reviewers, () => { changed(); drawInspector(); });
        inputFor(fields, gate, "model", "Общая модель ревьюеров", {choices:activeCatalog, nullable:true}, changed);
        for (const role of gate.reviewers) reviewerModel(fields, gate, role);
        promptField(fields, "reviewer");
        for (const role of gate.reviewers) promptField(fields, "reviewer:" + role);
      }
      if (selected === "approve") {
        fields.append(el("p", "Когда приёмка требуется, человек принимает одно общее решение по всем стори: принять результат или вернуть выбранные стори на доработку.", "graph-note"));
        if (["agent", "hybrid"].includes(gate.mode)) {
          fields.append(el("p", "Заключения Pass и Reject — рекомендации. Даже при Reject человек может принять результат.", "graph-note"));
        }
      } else if (selected === "architect" && gate.mode === "hybrid") {
        inputFor(fields, gate, "human_condition", "Когда запрашивать решение", {choices:choices.human_condition}, changed);
      } else if (gate.mode === "hybrid") {
        fields.append(el("p", "После Pass решение человека обязательно.", "graph-note"));
      } else if (gate.mode === "human") {
        fields.append(el("p", "Решение человека запрашивается всегда.", "graph-note"));
      }
      if (selected !== "approve" && gate.mode !== "off") {
        const input = inputFor(fields, gate, "max_retries", "Лимит повторов при отклонении", {}, changed);
        input.min = "0"; input.step = "1";
      }
    }
  }

  function drawCompletion() {
    extra.replaceChildren(el("summary", "Завершение и отчёт"));
    const fields = group("После последней фазы");
    fields.disabled = readOnly;
    inputFor(fields, draft.completion, "auto_commit", labels.auto_commit, {}, changed);
    fields.append(el("p", "Отчёт summary_report.md и учёт расходов включены.", "graph-note"));
    extra.append(fields);
  }

  let sourceGeneration = 0;
  let presets = {};
  let templates = [];
  let proposal = null;
  let selectedSource = "";
  const proposalBox = el("div");
  function sourceError(e) { error.textContent = e.message; }
  function applyConfig(value) {
    if (!value?.phases || !PHASES.every(([id]) => value.phases[id])) throw Error("Получен неполный граф");
    draft = clone(value);
    proposal = null;
    proposalBox.replaceChildren();
    schedule();
    drawMap(); drawInspector(); drawCompletion();
  }
  async function loadTemplates() {
    templates = await api(templatePath);
    renderSources();
  }
  function renderSources() {
    const wasOpen = tools.open;
    const summary = el("summary", "Пресеты и шаблоны");
    const selector = el("select");
    selector.append(option("", "Выберите граф"));
    for (const key of Object.keys(presets)) selector.append(option("p/" + key, presetNames[key] ?? key));
    for (const name of templates) selector.append(option("t/" + name, "Шаблон · " + name));
    selector.value = selectedSource;
    const apply = button("Применить к задаче", async () => {
      const generation = ++sourceGeneration;
      const selection = selector.value;
      if (!selection) return;
      try {
        const value = selection.startsWith("p/") ? presets[selection.slice(2)] :
          await api(templatePath + "&name=" + idPath(selection.slice(2)));
        if (generation === sourceGeneration) applyConfig(value);
      } catch (e) { sourceError(e); }
    });
    selector.addEventListener("change", () => { selectedSource = selector.value; sourceGeneration++; apply.disabled = !selector.value; });
    apply.disabled = !selector.value;
    const pool = el("div");
    field(pool, "Исходная конфигурация", selector);
    pool.append(apply);
    const save = group("Сохранить текущий граф как шаблон проекта");
    const name = el("input");
    field(save, "Название шаблона", name);
    const saveButton = button("Сохранить шаблон", async () => {
      const title = name.value.trim();
      if (!title) { name.setCustomValidity("Введите название шаблона"); name.reportValidity(); return; }
      saveButton.disabled = true;
      try {
        await flush();
        await api("/templates", {name:title, project_id:projectId ?? task?.project_id, config:clone(draft)});
        selectedSource = "t/" + title;
        await loadTemplates();
        saveStatus.textContent = "Шаблон сохранён";
      } catch (e) { sourceError(e); }
      finally { saveButton.disabled = false; }
    });
    name.addEventListener("input", () => name.setCustomValidity(""));
    save.append(saveButton);
    const router = group("Подбор по постановке");
    const modules = el("input");
    modules.placeholder = "Например, frontend, billing";
    field(router, "Затрагиваемые модули через запятую", modules);
    const suggest = button("Предложить граф", async () => {
      const generation = ++routerRevision;
      suggest.disabled = true;
      proposalBox.textContent = "Агент анализирует задачу…";
      try {
        await flush();
        const result = await api("/tasks/" + idPath(taskId) + "/router", {modules:modules.value.split(",").map(s => s.trim()).filter(Boolean)});
        if (generation !== routerRevision) return;
        proposal = result;
        proposalBox.replaceChildren(el("p", result.rationale), button("Применить предложение", () => {
          try { applyConfig(proposal.config); } catch (e) { sourceError(e); }
        }));
      } catch (e) { proposalBox.replaceChildren(); sourceError(e); }
      finally { suggest.disabled = false; }
    });
    router.append(suggest, proposalBox);
    tools.replaceChildren(summary, pool, save, router);
    tools.open = wasOpen;
  }

  drawMap(); drawCompletion();
  if (readOnly) snapshotPrompts = currentRun?.prompts ?? currentRun?.prompt_snapshot ?? null;
  drawInspector();
  if (!readOnly) {
    renderSources();
    api("/presets").then(result => { presets = result; renderSources(); }).catch(sourceError);
    loadTemplates().catch(sourceError);
    api(projectPath + "/prompts").then(result => {
      snapshotPrompts = result;
      drawInspector();
    }).catch(e => { promptError = e.message; drawInspector(); });
  }
  return {
    flush,
    getConfig: () => clone(draft),
    updateRun(value, events = []) {
      currentRun = value;
      let completed;
      returned = null;
      repeated.clear();
      for (const event of events) {
        if (event.kind === "phase_completed") completed = event;
        if (event.kind !== "transition" || !completed) continue;
        const sameStory = event.story_id === completed.story_id;
        const approvalRework = completed.phase === "approve" && completed.story_id == null;
        if (!sameStory && !approvalRework) { completed = null; continue; }
        const from = PHASES.findIndex(([id]) => id === completed.phase);
        const to = PHASES.findIndex(([id]) => id === event.phase);
        if (to >= 0 && to === from) repeated.add(event.phase);
        if (to >= 0 && to < from) returned = {from:PHASES[from], to:PHASES[to], story:event.story_id};
        completed = null;
      }
      recentTransition.hidden = !returned;
      recentTransition.textContent = returned ? ["Последний возврат", returned.from[1] + " → " + returned.to[1], returned.story].filter(Boolean).join(" · ") : "";
      drawMap();
    },
  };
}

