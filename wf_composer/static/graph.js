import {icon} from "./shell.js";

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
function workflowDraft(config) {
  const draft = clone(config);
  draft.phases.enrich.settings.briefing ??= true;
  return draft;
}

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
function field(parent, title, input, hideCaption = false) {
  const label = el("label", null, "graph-field");
  input.setAttribute("aria-label", title);
  if (hideCaption) label.append(input);
  else {
    const caption = el("span", title);
    if (input.type === "checkbox") label.append(input, caption);
    else label.append(caption, input);
  }
  parent.append(label);
}
function checkboxField(parent, title, checked, onChange) {
  const checkbox = el("input");
  checkbox.type = "checkbox";
  checkbox.checked = checked;
  checkbox.addEventListener("change", () => onChange(checkbox.checked));
  field(parent, title, checkbox);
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
    input.setCustomValidity("");
    if (!input.validity.valid || (input.type === "number" && input.value === "")) {
      if (input.type === "number" && input.value === "") input.setCustomValidity("Введите число");
      changed(false);
      return;
    }
    object[key] = input.type === "checkbox" ? input.checked : input.type === "number" ? input.valueAsNumber : input.value || (options?.nullable ? null : "");
    changed(true);
  });
  field(parent, title, input, options?.hideCaption);
  return input;
}
const labels = {
  briefing: "Брифинг", depth: "Глубина брифинга", respondent: "Кто отвечает", code_research: "Исследовать код проекта",
  use_glossary: "Сверяться с глоссарием", use_kb: "Использовать базу знаний",
  enrichment: "Обогащение контекста", mermaid: "Создавать диаграммы Mermaid",
  engine: "Движок SDD", decomposition_mode: "Декомпозиция",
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
  decomposition_mode: {existing: "Готовая иерархия или задача целиком", manual: "Вручную · подтвердить Epic и Story", auto: "Автоматически · предложить разбиение"},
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
const decompositionMode = settings => settings.decomposition_mode ?? (settings.auto_slice ? "auto" : "existing");
const cardOptions = {
  enrich: [["code_research", "Исследование кода"], ["briefing", "Брифинг"], ["use_glossary", "Глоссарий"], ["use_kb", "База знаний"]],
  architect: [["mermaid", "Диаграммы Mermaid"], ["use_kb", "База знаний"]],
  test_first: [["cfg", "Карта ветвлений"]],
  build: [["browser_tool", "Доступ к браузеру"]],
  verify: [["post_code", "Тесты после реализации"]],
  review: [["adversarial", "Перепроверка Adversarial"]],
};
const shortStepLabels = {
  adversarial:"Adversarial", "roles-test_completeness":"Полнота тестов", "roles-architecture_compliance":"Архитектура",
  "checks-mutation":"Мутации", "checks-complexity":"Сложность", post_code:"Пост-тесты",
};
const enrichComponents = [
  ["use_glossary", "Глоссарий", 0], ["briefing", "Брифинг", 3],
  ["use_kb", "База знаний", 6], ["code_research", "Исследование кода", 9],
  ["enrichment", "Обогащение контекста", 12],
];
const usesReviewers = gate => ["agent", "hybrid"].includes(gate.mode);
const usesHumanReview = gate => ["human", "hybrid"].includes(gate.mode);
const phaseIndents = {
  architect: {use_kb:0, design:6, mermaid:12},
  plan: {engine:0, decomposition_mode:18},
  test_first: {cfg:0, tests:12},
  build: {implementation:0, classification:12},
  verify: {post_code:0, language:3, checks:6, results:12},
  review: {trigger:0, roles:3, adversarial:6, thresholds:9, verdict:12, clean_runs_required:18},
  approve: {condition:0},
};
const gateIndents = {gate:13, reviewers:15, human:17};

function positionStep(bar, key, indent) {
  bar.dataset.step = key;
  bar.style.setProperty("--indent", indent + "%");
  return bar;
}

function phaseSteps(id, settings) {
  const steps = (cardOptions[id] || []).map(([key, label]) => ({
    key, label, enabled: settings[key], toggle() { settings[key] = !settings[key]; },
  }));
  const listKey = {verify: "checks", review: "roles", approve: "triggers"}[id];
  if (listKey && (id !== "approve" || settings.condition === "any_trigger")) {
    for (const [value, label] of Object.entries(lists[listKey])) {
      steps.push({key: listKey + "-" + value, label, enabled: settings[listKey].includes(value), toggle() {
        settings[listKey] = settings[listKey].includes(value) ?
          settings[listKey].filter(item => item !== value) : [...settings[listKey], value];
      }});
    }
  }
  return steps;
}

function timelineBar(caption, detail) {
  const bar = el("li", caption);
  if (detail) bar.append(el("small", detail));
  return bar;
}

function returnBar(caption, detail, target, kind) {
  const bar = timelineBar(caption, detail);
  if (target) {
    bar.dataset.returnTo = target;
    bar.dataset.returnKind = kind;
  }
  return bar;
}

function defectBar(caption, config) {
  const limit = config.phases.build.settings.max_corrections;
  const detail = limit ? "Дефект → Build · лимит " + limit : "Дефект → решение человека";
  const bar = returnBar(caption, detail, limit ? "build" : null, "defect");
  bar.title = "Лимит исправлений общий для Verify и Review одной Story. После исчерпания человек может добавить попытки" +
    (config.phases.architect.enabled ? " или вернуть Story в Architect." : ".");
  return bar;
}

// The engine checks the phase output before Plan decomposition and Review's clean-round count.
function timelineSteps(id, config) {
  if (id === "commit") return [timelineBar("Итоговый коммит")];
  const {settings, gate} = config.phases[id];
  const steps = [];
  function add(key, bar, slot = key) {
    steps.push(positionStep(typeof bar === "string" ? timelineBar(bar) : bar, key,
      phaseIndents[id]?.[slot] ?? gateIndents[slot]));
  }
  switch (id) {
    case "enrich":
      for (const [key, title, indent] of enrichComponents) {
        if (!settings[key]) continue;
        const bar = key === "briefing" ?
          timelineBar(title + " · " + choices.respondent[settings.respondent], choices.depth[settings.depth]) :
          timelineBar(title, key === "enrichment" ? choices.enrichment[settings.enrichment] : null);
        steps.push(positionStep(bar, key, indent));
      }
      break;
    case "architect":
      if (settings.use_kb) add("use_kb", "База знаний");
      add("design", "Технический дизайн");
      if (settings.mermaid) add("mermaid", "Построение диаграммы Mermaid");
      break;
    case "plan":
      add("engine", "План · " + (choices.engine[settings.engine] ?? settings.engine));
      break;
    case "test_first":
      if (settings.cfg) add("cfg", "Карта ветвлений");
      add("tests", "Написание тестов");
      break;
    case "build":
      add("implementation", settings.browser_tool ? "Реализация с доступом к браузеру" : "Реализация");
      add("classification", "Классификация изменений при наличии правок");
      break;
    case "verify":
      if (settings.post_code && !config.phases.test_first.enabled) add("post_code", "Тесты после реализации");
      for (const check of settings.checks) add("check:" + check, lists.checks[check], "checks");
      add("results", settings.checks.length ? defectBar("Итоги проверок", config) : "Итоги проверок");
      break;
    case "review": {
      for (const role of settings.roles) add("role:" + role, roles[role], "roles");
      if (settings.adversarial) add("adversarial", "Adversarial при наличии заключений");
      for (const [metric, threshold] of Object.entries(settings.thresholds)) {
        if (threshold != null) add("threshold:" + metric, labels[metric] + " · порог " + threshold, "thresholds");
      }
      const verify = config.phases.verify;
      const scans = verify.enabled && verify.settings.checks.some(key => ["sast", "dast"].includes(key));
      const thresholdCanReject = Object.values(settings.thresholds).some(value => value != null) &&
        (settings.threshold_verdict === "reject" || ["human", "hybrid"].includes(gate.mode));
      add("verdict", settings.roles.length || scans || thresholdCanReject ? defectBar("Вердикт ревью", config) : "Вердикт ревью");
      break;
    }
    case "approve":
      if (settings.condition === "any_trigger") {
        const triggers = settings.triggers.map(key => lists.triggers[key]);
        add("condition", "Условия приёмки · " + (triggers.join(", ") || "условия не выбраны"));
      }
      break;
  }
  function gateStep(caption) {
    if (id === "approve") return caption;
    const limit = gate.max_retries;
    return returnBar(caption, limit ? "Отклонено → повтор · лимит " + limit : "Отклонено → решение человека",
      limit ? id : null, "gate");
  }
  if (usesReviewers(gate)) {
    const action = id === "approve" ? "Заключение" : "Проверка";
    for (const role of gate.reviewers) {
      const name = Object.hasOwn(lists.reviewers, role) ? lists.reviewers[role] : role;
      const step = gateStep(action + " · " + name);
      add("reviewer:" + role, step, "reviewers");
    }
  }
  if (id === "approve") {
    add("human", settings.condition === "always" ? "Решение человека" : "Решение при эскалации");
  } else if (usesHumanReview(gate)) {
    const step = gateStep(id === "architect" && gate.mode === "hybrid" && gate.human_condition === "on_findings" ?
      "Решение при замечаниях" : "Решение человека");
    add("human", step);
  }
  if (id === "plan") {
    const mode = decompositionMode(settings);
    if (mode === "manual") add("decomposition_mode", "Утверждение иерархии при необходимости");
    if (mode === "auto") {
      add("decomposition_mode", "Предложение Epic и Story при необходимости");
      add("decomposition_approval", "Согласование разбиения", "decomposition_mode");
    }
  }
  if (id === "review" && settings.clean_runs_required > 1) {
    add("clean_runs_required", returnBar("Чистых раундов подряд · " + settings.clean_runs_required, "Повтор до набора серии", id, "clean"));
  }
  return steps;
}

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

export function mountGraph(container, {task, config, api, onSave, projectId, run = null, models = [], preview = false, demo = false,
  storiesPanel = null, inspectorHost = null, presetHost = null, onInspect = null, onEditHierarchy = null}) {
  let draft = workflowDraft(config);
  let currentRun = run;
  let returned = null;
  const repeated = new Set();
  const passed = new Map();
  const pendingRework = new Map();
  const readOnly = preview || Boolean(run);
  let editingPhase = null;
  const phaseReviewerRoles = new Map();
  const timelineSelections = new Map();
  const openReviewerSettings = new Set();
  const openPhaseSettings = new Set();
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
  let snapshotPrompts = run?.prompts ?? run?.prompt_snapshot ?? null;
  let promptError = "";
  let pendingPrompts = new Map();
  let activeCatalog = modelChoices(models);
  const editor = el("section", null, "graph-editor");
  editor.dataset.mode = run ? "run" : preview ? "preview" : "edit";
  const toolbar = el("div", null, "graph-toolbar");
  const saveStatus = el("span", null, "graph-note");
  saveStatus.setAttribute("role", "status");
  const error = el("div");
  error.setAttribute("role", "alert");
  const layout = el("div", null, storiesPanel ? "graph-layout has-stories" : "graph-layout");
  const map = el("section", null, "graph-map");
  map.setAttribute("aria-label", "Карта фаз");
  const inspector = el("section", null, "graph-inspector");
  const extra = el("details", null, "graph-extra");
  const tools = el("details", null, "graph-extra");
  const list = el("div", null, "pipeline-viewport");
  list.tabIndex = 0;
  list.setAttribute("role", "region");
  list.setAttribute("aria-label", "Карточки фаз");
  const pipeline = el("div", null, "pipeline-content");
  const svg = name => document.createElementNS("http://www.w3.org/2000/svg", name);
  const links = svg("svg"), defs = svg("defs"), arrow = svg("marker"), tip = svg("path");
  const arrowId = "phase-arrow-" + crypto.randomUUID();
  arrow.id = arrowId;
  for (const [key, value] of Object.entries({viewBox:"0 0 6 6", refX:6, refY:3,
    markerWidth:6, markerHeight:6, orient:"auto", markerUnits:"userSpaceOnUse"})) arrow.setAttribute(key, value);
  tip.setAttribute("d", "M0 0 L6 3 L0 6 Z");
  arrow.append(tip); defs.append(arrow);
  links.classList.add("graph-links");
  links.setAttribute("aria-hidden", "true");
  links.setAttribute("preserveAspectRatio", "none");
  let linkFrame = 0;
  function updateLinks() {
    linkFrame = 0;
    updateReturnLinks();
    const box = links.getBoundingClientRect();
    if (!box.width || !box.height) return;
    links.setAttribute("viewBox", [0, 0, box.width, box.height].join(" "));
    const nodes = [...pipeline.querySelectorAll(".graph-node,.graph-delivery")];
    const paths = [];
    for (let i = 1; i < nodes.length; i++) {
      const from = nodes[i-1].getBoundingClientRect(), to = nodes[i].getBoundingClientRect();
      const sameRow = Math.min(from.bottom, to.bottom) > Math.max(from.top, to.top);
      const startX = (sameRow ? from.right : from.left + from.width / 2) - box.left;
      const endX = (sameRow ? to.left : to.left + to.width / 2) - box.left;
      const startY = (sameRow ? from.top + from.height / 2 : from.bottom) - box.top;
      const endY = (sameRow ? to.top + to.height / 2 : to.top) - box.top;
      const midY = (startY + endY) / 2;
      const path = svg("path");
      let route = `M ${startX} ${startY}`;
      if (sameRow) route += ` L ${endX} ${endY}`;
      else if (nodes[i-1].closest("ol") !== nodes[i].closest("ol")) {
        route += ` V ${startY + 5 * zoom} H ${box.width - 2 * zoom} V ${endY - 5 * zoom} H ${endX} V ${endY}`;
      } else route += ` V ${midY} H ${endX} V ${endY}`;
      path.setAttribute("d", route);
      path.setAttribute("marker-end", "url(#" + arrowId + ")");
      path.classList.toggle("skipped", nodes[i].dataset.state === "off");
      paths.push(path);
    }
    links.replaceChildren(defs, ...paths);
  }
  function queueLinks() {
    if (!linkFrame) linkFrame = requestAnimationFrame(updateLinks);
  }
  const layoutObserver = new ResizeObserver(queueLinks);
  layoutObserver.observe(pipeline);
  const contextRow = el("div", null, "graph-context-row");
  const contextTier = el("ol", null, "context-tier");
  const storyFlow = el("div", null, "fanout-info");
  const flowTitle = el("strong");
  const flowDetail = el("small");
  const flowIcon = el("span", "⑂", "flow-icon");
  flowIcon.setAttribute("aria-hidden", "true");
  storyFlow.append(flowIcon, flowTitle, flowDetail);
  contextRow.append(contextTier);
  const executionTier = el("ol", null, "execution-tier");
  executionTier.start = 4;
  pipeline.append(links, el("h4", "Общий контекст", "tier-label"), contextRow,
    el("h4", "Исполнение и приёмка", "tier-label"), executionTier);
  list.append(pipeline);
  const mapHeading = el("div", null, "graph-heading");
  const diagram = el("section", null, "workflow-diagram");
  diagram.setAttribute("aria-label", "Схема воркфлоу");
  const route = el("ol", null, "workflow-route");
  route.setAttribute("aria-label", "Порядок выполнения");
  const returns = svg("svg");
  returns.classList.add("workflow-returns");
  returns.setAttribute("aria-hidden", "true");
  const returnDefs = defs.cloneNode(true);
  const returnArrowId = arrowId + "-return";
  returnDefs.firstElementChild.id = returnArrowId;
  returnDefs.querySelector("path").setAttribute("fill", "context-stroke");
  function updateReturnLinks() {
    const box = returns.getBoundingClientRect();
    const paths = [];
    for (const source of route.querySelectorAll("[data-return-to]")) {
      const target = route.querySelector('[data-lane="' + source.dataset.returnTo + '"] .workflow-steps > li:not([data-active=false])');
      if (!target || !box.width) continue;
      const from = source.getBoundingClientRect(), to = target.getBoundingClientRect();
      const kind = source.dataset.returnKind;
      const startX = from.left - box.left, endX = to.left - box.left;
      const rail = endX - ({defect: 12, gate: 7, clean: 14}[kind]);
      const startY = from.top + from.height / 2 - box.top;
      const endY = to.top + to.height / 2 - box.top + (kind === "clean" ? 4 : 0);
      const path = svg("path");
      path.setAttribute("d", `M ${startX} ${startY} H ${rail} V ${endY} H ${endX}`);
      path.setAttribute("marker-end", "url(#" + returnArrowId + ")");
      path.dataset.kind = kind;
      paths.push(path);
    }
    returns.replaceChildren(returnDefs, ...paths);
  }
  layoutObserver.observe(diagram);
  const emptyRoute = el("p", "Нет участвующих фаз", "graph-note");
  const omitted = el("p", null, "workflow-omitted graph-note");
  diagram.append(route, returns, emptyRoute, omitted);
  const phaseCount = el("span", null, "graph-note");
  const mapTools = el("div", null, "graph-map-tools");
  let zoom = 1;
  const resetZoom = button("100%", () => scaleMap(1));
  resetZoom.setAttribute("aria-label", "Сбросить масштаб карты");
  resetZoom.title = "Ctrl/⌘ + колесо — масштаб. Нажмите для возврата к 100%.";
  function scaleMap(next, cursorX = 0, cursorY = 0) {
    if (next === zoom) return;
    const ratio = next / zoom;
    const anchorX = (list.scrollLeft + cursorX) * ratio - cursorX;
    const anchorY = (list.scrollTop + cursorY) * ratio - cursorY;
    zoom = next;
    pipeline.style.zoom = String(next);
    pipeline.style.width = next === 1 ? "" : Math.round(next * 100) + "%";
    list.scrollTo(anchorX, anchorY);
    resetZoom.textContent = Math.round(next * 100) + "%";
    queueLinks();
  }
  list.addEventListener("wheel", event => {
    if (!(event.ctrlKey || event.metaKey) || !event.deltaY) return;
    event.preventDefault();
    const rect = list.getBoundingClientRect();
    const next = Math.max(.6, Math.min(1.8, Math.round((zoom - Math.sign(event.deltaY) * .1) * 10) / 10));
    scaleMap(next, event.clientX - rect.left, event.clientY - rect.top);
  }, {passive:false});
  mapTools.append(phaseCount);
  mapHeading.append(el("h3", "Карта фаз"), mapTools);
  const settingsHeading = el("div", null, "graph-heading phase-settings-heading");
  const zoomTools = el("div", null, "graph-map-tools");
  zoomTools.append(resetZoom);
  settingsHeading.append(el("h3", readOnly ? "Параметры фаз" : "Настройка фаз"), zoomTools);
  const recentTransition = el("p", null, "graph-note");
  recentTransition.hidden = true;
  const columns = el("div", null, "phase-workspace");
  const timelineColumn = el("div", null, "timeline-column");
  const timelineViewport = el("div", null, "timeline-viewport");
  timelineViewport.append(diagram);
  timelineColumn.append(mapHeading, timelineViewport, storyFlow, recentTransition);
  const settingsColumn = el("section", null, "phase-settings-panel");
  settingsColumn.setAttribute("aria-label", readOnly ? "Параметры фаз" : "Настройка фаз");
  settingsColumn.append(settingsHeading, list);
  columns.append(timelineColumn, settingsColumn);
  map.append(columns);
  layout.append(map);
  if (storiesPanel) layout.append(storiesPanel);
  (inspectorHost || layout).append(inspector);
  if (preview) {
    const presetTitle = presetNames[draft.preset_name]?.split(" · ").at(-1) ?? draft.preset_name;
    toolbar.append(el("h2", "Предпросмотр · " + presetTitle));
    editor.append(toolbar);
  } else {
    toolbar.append(saveStatus);
    mapTools.prepend(toolbar);
  }
  const settingsBar = el("div", null, "graph-settings-bar");
  settingsBar.append(extra);
  if (!readOnly) settingsBar.append(tools);
  editor.append(error, layout, settingsBar);
  container.replaceChildren(editor);

  const invalidField = () => map.querySelector(":is(input,select,textarea):invalid") || inspector.querySelector(":is(input,select,textarea):invalid");
  const valid = () => !invalidField();
  function beforeUnload(event) {
    event.preventDefault();
    event.returnValue = "";
  }
  function schedule(onClose = false) {
    revision++;
    window.addEventListener("beforeunload", beforeUnload);
    error.textContent = "";
    saveStatus.textContent = onClose ? "Есть изменения" : "Сохранение…";
    clearTimeout(timer);
    if (!onClose) timer = setTimeout(() => flush().catch(() => {}), 280);
  }
  async function flush() {
    clearTimeout(timer);
    if (readOnly) return;
    if (!valid()) {
      error.textContent = "Исправьте значение в настройках фазы.";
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
          syncPrompts(record.phase);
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

  function selectPhase(id, inspect = true, section = tab) {
    if (!PHASES.some(([key]) => key === id)) return;
    if (!valid()) { invalidField()?.reportValidity(); return; }
    selected = id;
    tab = section;
    drawMap();
    drawInspector();
    if (!inspect) return;
    onInspect?.(id);
    if (inspectorHost || window.matchMedia("(max-width: 850px)").matches || inspector.getBoundingClientRect().top > window.innerHeight - 100) {
      inspector.tabIndex = -1;
      inspector.focus({preventScroll:true});
      inspector.scrollIntoView({block:"start"});
    }
  }
  function editCard(id, edit) {
    if (readOnly) return;
    if (!valid()) { invalidField()?.reportValidity(); return; }
    selected = id;
    edit();
    changed();
    drawInspector();
  }
  function cycleGate(id) {
    const gate = draft.phases[id].gate;
    const modes = Object.keys(GATES);
    editCard(id, () => {
      gate.mode = modes[(modes.indexOf(gate.mode) + 1) % modes.length];
      if (["agent", "hybrid"].includes(gate.mode) && !gate.reviewers.length) gate.reviewers = ["judge"];
    });
  }
  function isPassed(id) {
    const finished = passed.get(id);
    if (!finished?.size || pendingRework.get(id)?.size) return false;
    if (["enrich", "architect", "plan", "approve"].includes(id)) return finished.has(null);
    return Boolean(currentRun?.stories?.length) && currentRun.stories.every(story => finished.has(story.id));
  }
  function deliveryNode() {
    const result = currentRun?.delivery;
    const build = draft.phases.build.enabled, checked = draft.completion.auto_commit;
    const node = button("", () => {
      if (readOnly || !build || !valid()) { invalidField()?.reportValidity(); return; }
      draft.completion.auto_commit = !draft.completion.auto_commit;
      changed();
    });
    node.className = "graph-delivery";
    node.dataset.focusKey = "delivery";
    const title = el("strong", "Commit");
    const state = result?.merged ? "Слито" : result?.commit ? "Коммит " + result.commit.slice(0, 8) :
      result?.status === "empty" ? "Без изменений" : !build ? "Build выключен" : checked ? "Включён" : "Выключен";
    const marker = el("span", checked ? "×" : "", "check-mark");
    marker.setAttribute("aria-hidden","true");
    node.append(marker, title, el("small", state));
    node.setAttribute("aria-label", "Commit · автокоммит");
    node.setAttribute("aria-pressed", String(checked));
    node.setAttribute("aria-disabled", String(readOnly || !build));
    node.title = "Автокоммит сохраняет изменения задачи одним коммитом после успешного завершения. Для него нужен Build. Слияние в базовую ветку выбирается при запуске.";
    node.dataset.state = build && checked ? "on" : "off";
    return node;
  }
  function effectivePhases() {
    return PHASES.filter(([id]) => draft.phases[id].enabled && (!dependants.has(id) || draft.phases.build.enabled));
  }
  async function togglePhaseEditor(id) {
    if (readOnly) return;
    const invalid = invalidField();
    if (invalid) {
      if (diagram.contains(invalid) && invalid.closest("details")) invalid.closest("details").open = true;
      invalid.reportValidity();
      return;
    }
    const next = editingPhase === id ? null : id;
    if (editingPhase) {
      try { await flush(); } catch (e) {
        const notice = diagram.querySelector(".timeline-save-error");
        if (notice) notice.textContent = e.message;
        return;
      }
      if (!valid()) { invalidField()?.reportValidity(); return; }
    }
    editingPhase = next;
    drawDiagram(effectivePhases());
    diagram.querySelector('[data-edit-phase="' + id + '"]')?.focus({preventScroll:true});
  }
  function phaseEditButton(id, title) {
    const open = editingPhase === id;
    const control = button("", () => togglePhaseEditor(id));
    control.dataset.editPhase = id;
    control.className = "timeline-edit-button";
    control.title = open ? "Сохранить и закрыть настройки " + title : "Настроить " + title + " на карте";
    control.setAttribute("aria-label", control.title);
    control.setAttribute("aria-expanded", String(open));
    control.append(icon(open ? "x" : "settings-2"));
    return control;
  }
  function phaseEditor(lane, heading, id, title, enabled) {
    const phase = draft.phases[id], {settings, gate} = phase;
    const stages = el("ol", null, "workflow-steps");
    function disclosure(parent, key, title) {
      const details = el("details", null, "timeline-disclosure");
      const stateKey = id + "/" + key;
      details.append(el("summary", title));
      details.dataset.disclosure = stateKey;
      details.open = openPhaseSettings.has(stateKey);
      details.addEventListener("toggle", () => {
        if (!details.isConnected) return;
        if (details.open) openPhaseSettings.add(stateKey);
        else openPhaseSettings.delete(stateKey);
      });
      const body = el("div", null, "timeline-settings");
      details.append(body);
      parent.append(details);
      return body;
    }
    function refreshSteps() {
      const currentSteps = new Map(timelineSteps(id, draft).map(bar => [bar.dataset.step, bar]));
      for (const bar of stages.children) {
        const key = bar.dataset.step;
        if (key === "thresholds") bar.dataset.active = String(enabled && Object.values(settings.thresholds).some(value => value != null));
        if (key === "clean_runs_required") bar.dataset.active = String(enabled && settings.clean_runs_required > 1);
        const current = currentSteps.get(key);
        if (enabled && current?.dataset.returnTo) {
          bar.dataset.returnTo = current.dataset.returnTo;
          bar.dataset.returnKind = current.dataset.returnKind;
        } else {
          delete bar.dataset.returnTo;
          delete bar.dataset.returnKind;
        }
      }
      queueLinks();
    }
    function update(ok = true, structural = false) {
      markChanged(ok, true);
      if (!ok) return;
      const active = document.activeElement;
      const label = lane.contains(active) && active.getAttribute("aria-label");
      const step = active.closest("[data-step]")?.dataset.step;
      if (structural) {
        for (const details of lane.querySelectorAll(".timeline-disclosure[open][data-disclosure]")) {
          openPhaseSettings.add(details.dataset.disclosure);
        }
      } else refreshSteps();
      drawMap(structural);
      if (selected === id) drawInspector();
      if (structural && label) {
        const editedLane = diagram.querySelector("[data-editing]");
        const scope = step ? editedLane?.querySelector('[data-step="' + CSS.escape(step) + '"]') : editedLane;
        scope?.querySelector('[aria-label="' + CSS.escape(label) + '"]')?.focus({preventScroll:true});
      }
    }

    const toggle = button("", () => {
      if (!valid()) { invalidField()?.reportValidity(); return; }
      phase.enabled = !phase.enabled;
      update(true, true);
    });
    toggle.className = "timeline-phase-switch";
    toggle.setAttribute("role", "switch");
    toggle.setAttribute("aria-label", "Фаза " + title);
    toggle.setAttribute("aria-checked", String(phase.enabled));
    heading.append(toggle, phaseEditButton(id, title));

    const execution = el("div", null, "timeline-general");
    inputFor(execution, phase, "model", "Модель исполнителя", {choices:activeCatalog, nullable:true, hideCaption:true}, update);
    promptField(disclosure(execution, "executor", "Промпт"), id, "executor");
    if (dependants.has(id) && !draft.phases.build.enabled) {
      execution.append(el("p", "Фаза выполняется при включённом Build.", "graph-note"));
    }
    const notice = el("span", null, "timeline-save-error");
    notice.setAttribute("role", "alert");
    execution.append(notice);
    lane.append(execution, stages);

    function add(key, title, active = true, slot = key, indent) {
      const bar = positionStep(el("li", title), key, indent ?? phaseIndents[id]?.[slot] ?? gateIndents[slot]);
      bar.dataset.active = String(enabled && active);
      stages.append(bar);
      return bar;
    }
    function settingsStep(key, title, keys = [key], active = true) {
      const body = disclosure(add(key, null, active), key, title);
      for (const fieldKey of keys) renderSetting(body, id, fieldKey, update);
      return body;
    }
    function optional(key, title, indent, effective = true) {
      const bar = add(key, null, effective && settings[key], key, indent);
      inputFor(bar, settings, key, title, {}, ok => {
        bar.dataset.active = String(enabled && effective && settings[key]);
        update(ok);
      });
    }
    function settingOrder(key, catalog) {
      const stateKey = id + "/" + key;
      if (!timelineSelections.has(stateKey)) timelineSelections.set(stateKey, new Set(settings[key]));
      const order = timelineSelections.get(stateKey);
      for (const value of [...settings[key], ...Object.keys(catalog)]) order.add(value);
      return [...order];
    }
    function settingCheckbox(parent, key, value, title, order, afterChange = () => {}) {
      const selected = settings[key].includes(value);
      checkboxField(parent, title, selected, checked => {
        settings[key] = order.filter(item => item === value ? checked : settings[key].includes(item));
        afterChange(checked);
        update(true, true);
      });
    }

    switch (id) {
      case "enrich":
        for (const [key, title, indent] of enrichComponents) {
          if (key === "enrichment") {
            const bar = add(key, null, true, key, indent);
            inputFor(disclosure(bar, key, title), settings, key, "Режим обогащения", {choices:choices.enrichment}, update);
          } else if (key === "briefing") {
            const bar = add(key, null, settings.briefing, key, indent);
            inputFor(bar, settings, key, title, {}, ok => {
              if (settings.briefing) openPhaseSettings.add(id + "/" + key);
              else bar.querySelector("details")?.remove();
              update(ok, true);
            });
            if (settings.briefing) {
              const body = disclosure(bar, key, "Настройки брифинга");
              for (const fieldKey of ["depth", "respondent"]) renderSetting(body, id, fieldKey, update);
            }
          } else optional(key, title, indent);
        }
        break;
      case "architect":
        optional("use_kb", "База знаний");
        add("design", "Технический дизайн");
        optional("mermaid", "Построение диаграммы Mermaid");
        break;
      case "plan":
        settingsStep("engine", "План");
        break;
      case "test_first":
        optional("cfg", "Карта ветвлений");
        add("tests", "Написание тестов");
        break;
      case "build":
        settingsStep("implementation", "Реализация", ["browser_tool", "max_corrections"]);
        add("classification", "Классификация изменений при наличии правок");
        break;
      case "verify": {
        optional("post_code", "Тесты после реализации", undefined, !draft.phases.test_first.enabled);
        settingsStep("language", "Команды проверки");
        const checks = settingOrder("checks", lists.checks);
        for (const check of checks) {
          const bar = add("check:" + check, null, settings.checks.includes(check), "checks");
          settingCheckbox(bar, "checks", check, lists.checks[check], checks);
        }
        add("results", "Итоги проверок");
        break;
      }
      case "review": {
        settingsStep("trigger", "Запуск ревью");
        const reviewRoles = settingOrder("roles", roles);
        for (const role of [...reviewRoles, "adversarial"]) {
          const adversarial = role === "adversarial";
          const key = adversarial ? role : "role:" + role;
          const checked = adversarial ? settings.adversarial : settings.roles.includes(role);
          const bar = add(key, null, checked, adversarial ? role : "roles");
          const open = value => {
            if (value) openPhaseSettings.add(id + "/" + key);
            else bar.querySelector("details")?.remove();
          };
          if (adversarial) {
            inputFor(bar, settings, role, labels.adversarial, {}, ok => {
              open(settings.adversarial);
              update(ok, true);
            });
          } else settingCheckbox(bar, "roles", role, roles[role], reviewRoles, open);
          if (checked) {
            const body = disclosure(bar, key, "Настройки · " + reviewerName(role));
            reviewerModel(body, gate, role, update);
            promptField(body, id, "reviewer:" + role);
          }
        }
        settingsStep("thresholds", "Пороги качества", ["thresholds", "threshold_verdict"]);
        add("verdict", "Вердикт ревью");
        break;
      }
      case "approve":
        settingsStep("condition", "Условия приёмки",
          settings.condition === "any_trigger" ? ["condition", "triggers"] : ["condition"]);
        break;
    }

    if (id !== "approve") {
      const gateBar = add("gate", null, gate.mode !== "off");
      if (gate.mode === "off") gateBar.textContent = "Проверка результата";
      else renderGateRetries(disclosure(gateBar, "gate", "Проверка результата"), gate, update);
    }
    stages.append(...phaseGateReviewerBars(id, update, enabled));
    if (id === "approve") {
      add("human", settings.condition === "always" ? "Решение человека" : "Решение при эскалации");
    } else {
      const human = add("human", null, usesHumanReview(gate));
      renderGateHumanCheckbox(human, gate, update);
      if (id === "architect" && gate.mode === "hybrid") {
        inputFor(disclosure(human, "human", "Условие решения"), gate, "human_condition",
          "Когда запрашивать решение", {choices:choices.human_condition}, update);
      }
    }
    if (id === "plan") {
      const mode = decompositionMode(settings);
      const body = disclosure(add("decomposition_mode", null, mode !== "existing"), "decomposition_mode", "Декомпозиция");
      renderDecomposition(body, settings, update);
      add("decomposition_approval", "Согласование разбиения", mode === "auto", "decomposition_mode");
    }
    if (id === "review") settingsStep("clean_runs_required", "Чистые раунды");
    refreshSteps();
    return stages;
  }
  function drawDiagram(enabledPhases) {
    const enabledIds = new Set(enabledPhases.map(([id]) => id));
    const lanes = PHASES.filter(([id]) => enabledIds.has(id) || id === editingPhase);
    if (draft.phases.build.enabled && draft.completion.auto_commit) lanes.push(["commit", "Commit"]);
    let row = editingPhase ? 3 : 2;
    diagram.style.setProperty("--lane-count", Math.max(1, lanes.length));
    diagram.classList.toggle("editing-phase", Boolean(editingPhase));
    route.replaceChildren(...lanes.map(([id, title], index) => {
      const lane = el("li", null, "workflow-lane");
      lane.dataset.lane = id;
      lane.style.setProperty("--column", index + 1);
      const inlineEditor = id === editingPhase;
      const heading = el("h4", inlineEditor ? null : title);
      if (!readOnly && id !== "commit" && !inlineEditor) heading.append(phaseEditButton(id, title));
      lane.append(heading);
      if (inlineEditor) {
        lane.dataset.editing = "";
        lane.dataset.active = String(enabledIds.has(id));
        heading.append(el("span", title, "timeline-phase-title"));
      }
      if (id === "review" && !inlineEditor && draft.phases.review.settings.trigger !== "immediate") {
        heading.append(el("small", choices.trigger[draft.phases.review.settings.trigger]));
      }
      const steps = inlineEditor ? phaseEditor(lane, heading, id, title, lane.dataset.active === "true") : el("ol", null, "workflow-steps");
      steps.setAttribute("aria-label", "Этапы " + title);
      const bars = inlineEditor ? [...steps.children] : timelineSteps(id, draft);
      for (const [i, bar] of bars.entries()) {
        bar.style.setProperty("--row", row++);
        if (!bar.style.getPropertyValue("--indent")) {
          bar.style.setProperty("--indent", (bars.length > 1 ? 18 * i / (bars.length - 1) : 0) + "%");
        }
        if (!inlineEditor) steps.append(bar);
      }
      if (!inlineEditor) lane.append(steps);
      return lane;
    }));
    route.hidden = !lanes.length;
    emptyRoute.hidden = Boolean(lanes.length);
    const skipped = PHASES.filter(phase => !lanes.includes(phase));
    omitted.hidden = !skipped.length;
    omitted.replaceChildren(el("span", "Вне маршрута"), ...skipped.map(([id, title]) => {
      const label = el("span", title);
      if (!readOnly) label.append(phaseEditButton(id, title));
      return label;
    }));
    queueLinks();
  }
  function drawMap(refreshDiagram = true) {
    const focusKey = list.contains(document.activeElement) ? document.activeElement.dataset.focusKey : null;
    const scrollTop = list.scrollTop;
    const openPrompts = new Set([...list.querySelectorAll(".phase-prompts[open]")].map(node => node.dataset.phasePrompts));
    contextTier.replaceChildren();
    executionTier.replaceChildren();
    const enabledPhases = effectivePhases();
    if (refreshDiagram) drawDiagram(enabledPhases);
    phaseCount.textContent = "Включено фаз · " + enabledPhases.length + " / " + PHASES.length;
    const buildEnabled = draft.phases.build.enabled;
    flowTitle.textContent = buildEnabled ? (draft.phases.plan.enabled ? "Общий план → Story" : "Задача → Story") : "Build выключен";
    flowDetail.textContent = buildEnabled ? "Story выполняются последовательно в одном рабочем дереве задачи." :
      "Фазы Verify, Review и Approve зависят от Build и будут пропущены.";
    for (const [index, [id, title, name]] of PHASES.entries()) {
      const phase = draft.phases[id];
      const gatedByBuild = dependants.has(id) && !draft.phases.build.enabled;
      const enabled = phase.enabled && !gatedByBuild;
      const current = currentRun?.phase === id && ["running", "waiting"].includes(currentRun.status);
      const state = current ? currentRun.status : !enabled ? "off" : isPassed(id) ? "past" : "on";
      const caption = state === "running" ? "Выполняется" : state === "waiting" ? "Ожидает решения" :
        state === "past" ? "Пройдена" : gatedByBuild ? "Пропуск · Build выключен" : enabled ? "Включена" : "Выключена";
      const btn = el("article", null, "graph-node");
      btn.tabIndex = 0;
      btn.setAttribute("aria-label", title + " · " + name);
      btn.dataset.phase = id;
      btn.dataset.state = state;
      btn.dataset.selected = String(selected === id);
      btn.dataset.focusKey = id;
      btn.addEventListener("click", event => {
        if (!event.target.closest("button,input,select,label,summary,details")) selectPhase(id);
      });
      const header = el("span", null, "phase-top");
      if (readOnly) {
        const indicator = el("span", enabled ? "×" : "", "phase-indicator check-mark");
        indicator.setAttribute("aria-hidden", "true");
        header.append(indicator);
      } else {
        const toggle = button(enabled ? "×" : "", () => editCard(id, () => { phase.enabled = !phase.enabled; }));
        toggle.className = "square-switch";
        toggle.dataset.togglePhase = id;
        toggle.dataset.focusKey = id + "/toggle";
        toggle.setAttribute("aria-label", "Включить фазу " + title);
        toggle.setAttribute("aria-pressed", String(enabled));
        toggle.disabled = gatedByBuild;
        header.append(toggle);
      }
      const inspect = button(title, () => selectPhase(id));
      inspect.className = "phase-title";
      inspect.title = name;
      inspect.setAttribute("aria-label", "Открыть настройки " + title);
      inspect.dataset.focusKey = id + "/title";
      header.append(el("span", String(index + 1).padStart(2, "0"), "phase-number"), inspect);
      const model = readOnly ? el("small", phase.model || "env", "model-badge") : el("select", null, "model-badge");
      if (!readOnly) {
        for (const [slug, label] of Object.entries(activeCatalog)) model.append(option(slug, slug ? label : "env"));
        if (phase.model && !Object.hasOwn(activeCatalog, phase.model)) model.append(option(phase.model, phase.model));
        model.value = phase.model ?? "";
        model.disabled = !enabled;
        model.dataset.focusKey = id + "/model";
        model.setAttribute("aria-label", "Модель фазы " + title);
        model.onchange = () => editCard(id, () => { phase.model = model.value || null; });
      }
      model.title = phase.model ? "Модель исполнителя · " + phase.model : "Модель окружения";
      header.append(model);
      const steps = el("div", null, "phase-steps");
      steps.append(el("span", name, "phase-name"));
      if (id === "plan" && currentRun) {
        const mode = decompositionMode(phase.settings);
        steps.append(el("small", "SDD · " + (choices.engine[phase.settings.engine] ?? phase.settings.engine) +
          " · " + choices.decomposition_mode[mode], "phase-overview"));
      }
      for (const step of phaseSteps(id, phase.settings)) {
        const row = button("", () => editCard(id, step.toggle));
        row.className = "phase-option";
        row.dataset.focusKey = id + "/" + step.key;
        row.disabled = readOnly || !enabled;
        const marker = el("span", step.enabled ? "×" : "");
        marker.setAttribute("aria-hidden", "true");
        row.setAttribute("aria-label", title + " · " + step.label);
        row.setAttribute("aria-pressed", String(step.enabled));
        row.title = step.label;
        row.append(marker, shortStepLabels[step.key] || step.label);
        steps.append(row);
      }
      const fields = el("fieldset", null, "card-fields");
      fields.disabled = readOnly || !enabled;
      const cardChanged = (ok = true, rebuild = false) => {
        if (ok) selected = id;
        changed(ok, rebuild);
        if (ok && !rebuild) {
          for (const card of list.querySelectorAll(".graph-node")) card.dataset.selected = String(card.dataset.phase === id);
          for (const count of list.querySelectorAll("[data-limit]")) {
            count.textContent = count.dataset.limit === "build-corrections" ?
              draft.phases.build.settings.max_corrections : draft.phases[count.dataset.limit].gate.max_retries;
          }
        }
        if (ok && valid()) drawInspector();
      };
      renderSettings(fields, id, true, cardChanged);
      if (phase.gate.mode !== "off") {
        const gateFields = group("Проверка результата");
        renderGate(gateFields, id, true, cardChanged);
        if (gateFields.children.length > 1) fields.append(gateFields);
      }
      steps.append(fields);
      for (const [i, input] of fields.querySelectorAll("input,select,button").entries()) {
        input.dataset.focusKey = id + "/field/" + (input.getAttribute("aria-label") || i);
      }
      if (!preview) {
        const details = el("details", null, "phase-prompts");
        const summary = el("summary", "Инструкции");
        summary.dataset.focusKey = id + "/instructions";
        details.dataset.phasePrompts = id;
        details.append(summary);
        const showPrompts = () => {
          if (!details.open) { details.querySelector("fieldset")?.remove(); return; }
          if (details.querySelector("fieldset")) return;
          const inputs = el("fieldset", null, "card-fields");
          inputs.disabled = readOnly;
          const participants = new Set(id === "review" ? phase.settings.roles : []);
          if (id === "review" && phase.settings.adversarial) participants.add("adversarial");
          const judges = id !== "enrich" && ["agent", "hybrid"].includes(phase.gate.mode);
          if (judges) for (const role of phase.gate.reviewers) participants.add(role);
          promptField(inputs, id, "executor");
          if (judges || id === "review") promptField(inputs, id, "reviewer");
          for (const role of participants) promptField(inputs, id, "reviewer:" + role);
          details.append(inputs);
        };
        details.open = openPrompts.has(id);
        showPrompts();
        details.ontoggle = showPrompts;
        steps.append(details);
      }
      if (enabled) {
        const gate = phase.gate;
        const judges = ["agent", "hybrid"].includes(gate.mode) ? " · " + gate.reviewers.join(", ") : "";
        if (id === "approve") {
          if (judges) steps.append(el("small", "Рекомендации" + judges));
          steps.append(el("small", "Общее решение человека · " + choices.condition[phase.settings.condition]));
        } else {
          if (judges) steps.append(el("small", GATES[gate.mode] + judges));
          if (gate.mode !== "off") {
            const note = el("small", "↺ " + title + " · лимит "), count = el("span", gate.max_retries);
            count.dataset.limit = id;
            note.append(count); steps.append(note);
          }
        }
        if (["verify", "review"].includes(id)) {
          const note = el("small", "↳ Build · лимит "), count = el("span", draft.phases.build.settings.max_corrections);
          count.dataset.limit = "build-corrections";
          note.append(count); steps.append(note);
        }
      }
      if (repeated.has(id)) steps.append(el("small", "↺ Повтор фазы в этом запуске", "graph-actual-repeat"));
      if (returned?.from[0] === id) {
        steps.append(el("small", "↩ Возврат в " + returned.to[1], "graph-actual-return"));
      }
      const footer = el("span", null, "phase-bottom");
      const gateBadge = button(phase.gate.mode.toUpperCase(), () =>
        id === "enrich" ? selectPhase(id, true, "gate") : cycleGate(id));
      gateBadge.className = "gate gate-" + phase.gate.mode;
      gateBadge.title = (id === "approve" ? APPROVE_GATES : GATES)[phase.gate.mode];
      gateBadge.setAttribute("aria-label", "Гейт " + title + " · " + phase.gate.mode);
      gateBadge.disabled = readOnly || !enabled;
      gateBadge.dataset.focusKey = id + "/gate";
      footer.append(gateBadge, el("small", caption));
      btn.append(header, steps, footer);
      const li = el("li");
      li.append(btn);
      if (!enabled) li.className = "graph-skipped";
      const enabledIndex = enabledPhases.findIndex(([phaseId]) => phaseId === id);
      const next = enabledIndex >= 0 ? enabledPhases[enabledIndex + 1] : null;
      if (next && PHASES.indexOf(next) > index + 1) {
        steps.append(el("small", "↳ " + title + " → " + next[1], "graph-bypass"));
      }
      (index < 3 ? contextTier : executionTier).append(li);
    }
    const delivery = el("li", null, "graph-merge");
    delivery.append(deliveryNode());
    executionTier.append(delivery);
    list.scrollTop = scrollTop;
    if (focusKey) list.querySelector('[data-focus-key="' + CSS.escape(focusKey) + '"]')?.focus({preventScroll:true});
    queueLinks();
  }
  function handleMapKey(event) {
    if (event.altKey || event.ctrlKey || event.metaKey || event.target.closest("input,textarea,select,[contenteditable=true]")) return;
    const zone = event.target === container || event.target === map;
    const card = zone ? list.querySelector('.graph-node[data-selected="true"]') : event.target.closest(".graph-node");
    if (!card) return;
    const key = event.key.toLowerCase();
    const id = card.dataset.phase;
    if (["h","l","arrowleft","arrowright"].includes(key)) {
      event.preventDefault();
      const delta = key === "h" || key === "arrowleft" ? -1 : 1;
      const idx = PHASES.findIndex(([phase]) => phase === id);
      const next = PHASES[Math.max(0, Math.min(PHASES.length - 1, idx + delta))][0];
      selectPhase(next, false);
      list.querySelector('[data-phase="' + next + '"]').focus();
    } else if (["j","k","arrowup","arrowdown"].includes(key)) {
      event.preventDefault();
      const options = Array.from(card.querySelectorAll(".phase-option:enabled"));
      const index = options.indexOf(event.target);
      const delta = key === "j" || key === "arrowdown" ? 1 : -1;
      const next = Math.max(-1, Math.min(options.length - 1, index + delta));
      (options[next] || card).focus();
    } else if (key === "g") {
      event.preventDefault();
      card.querySelector(".gate:enabled")?.click();
    } else if (key === " " && (zone || event.target === card)) {
      event.preventDefault();
      card.querySelector(".square-switch:enabled")?.click();
    } else if (key === "enter" && (zone || event.target === card)) {
      event.preventDefault();
      selectPhase(id);
    }
  }
  container.addEventListener("keydown", handleMapKey);
  function markChanged(ok, onClose = false) {
    if (ok) {
      draft.preset_name = "custom";
      activeSource = "";
      if (quick) quick.value = "";
      schedule(onClose);
    }
    else { clearTimeout(timer); saveStatus.textContent = "Нужно исправление"; }
  }
  function changed(ok = true, rebuild = true) {
    markChanged(ok);
    if (!ok) return;
    if (rebuild) drawMap();
    else drawDiagram(effectivePhases());
  }
  function renderSetting(parent, id, key, update) {
    const object = draft.phases[id].settings, value = object[key];
    const onChange = ok => update(ok, ["roles", "adversarial", "condition", "briefing"].includes(key));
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
          update(input.validity.valid);
        });
        field(box, labels[k] ?? k, input);
      }
      parent.append(box);
    } else {
      const input = inputFor(parent, object, key, labels[key] ?? key, {choices: choices[key]}, onChange);
      if (id === "enrich" && ["depth", "respondent"].includes(key)) input.disabled = !object.briefing;
      if (key === "language") input.required = true;
      if (typeof value === "number") {
        input.min = key === "clean_runs_required" ? "1" : "0";
        input.step = "1";
      }
    }
  }
  function renderDecomposition(parent, settings, update) {
    const mode = decompositionMode(settings);
    const select = el("select");
    for (const [key, label] of Object.entries(choices.decomposition_mode)) select.append(option(key, label));
    select.value = mode;
    select.onchange = () => {
      settings.decomposition_mode = select.value;
      settings.auto_slice = select.value === "auto";
      update(true, true);
    };
    field(parent, labels.decomposition_mode, select);
    if (mode === "manual" && onEditHierarchy && !readOnly) {
      parent.append(button("Открыть Epic и Story", onEditHierarchy));
    }
  }
  function renderSettings(parent, id, compact, update) {
    const phase = draft.phases[id], object = phase.settings;
    for (const [key, value] of Object.entries(object)) {
      if (key === "auto_slice" || key === "decomposition_mode") continue;
      if (key === "triggers" && object.condition !== "any_trigger") continue;
      if (compact && (Array.isArray(value) || typeof value === "boolean")) continue;
      renderSetting(parent, id, key, update);
    }
    if (id === "plan") renderDecomposition(parent, object, update);
    if (id === "review") {
      const participants = [...object.roles];
      if (object.adversarial) participants.push("adversarial");
      for (const role of participants) reviewerModel(parent, phase.gate, role, update);
    }
  }
  function reviewerName(role) {
    if (Object.hasOwn(lists.reviewers, role)) return lists.reviewers[role];
    return role === "adversarial" ? "Adversarial" : role;
  }
  function reviewerModel(parent, gate, role, update, fallback = "Наследовать общую модель") {
    gate.reviewer_models ??= {};
    if (role in gate.reviewer_models && !Object.hasOwn(gate.reviewer_models, role)) {
      Object.defineProperty(gate.reviewer_models, role, {value: null, writable: true, enumerable: true});
    }
    inputFor(parent, gate.reviewer_models, role, "Модель · " + reviewerName(role),
      {choices:{...activeCatalog, "":fallback}, nullable:true}, update);
  }
  function promptField(parent, phase, role) {
    if (preview) return;
    const box = el("div", null, "prompt-record");
    box.dataset.promptPhase = phase;
    box.dataset.promptRole = role;
    parent.append(box);
    renderPrompt(box);
  }
  function syncPrompts(phase, edited = null) {
    for (const host of [map, inspector]) {
      for (const box of host.querySelectorAll('[data-prompt-phase="' + phase + '"]')) {
        const input = box.querySelector("textarea");
        if (!input) continue;
        const role = box.dataset.promptRole;
        const record = snapshotPrompts?.[phase]?.[role];
        const sameRole = edited && edited.closest(".prompt-record").dataset.promptRole === role;
        if (input !== edited && (sameRole || input !== document.activeElement)) {
          input.value = sameRole ? edited.value : pendingPrompts.get(phase + "/" + role)?.text ?? record?.text ?? "";
        }
        promptInfo(box, phase, role, record);
      }
    }
  }
  function promptInfo(box, phase, role, record) {
    const info = readOnly ? "Инструкция на момент старта" : "Инструкция проекта для следующих запусков";
    box.querySelector(".prompt-version").textContent = info + (record?.version ? " · версия " + record.version : "");
    if (role.startsWith("reviewer:") && !record) {
      box.querySelector("textarea").placeholder = pendingPrompts.get(phase + "/reviewer")?.text ||
        snapshotPrompts?.[phase]?.reviewer?.text || "Общий промпт ревьюера";
    }
  }
  function renderPrompt(box) {
    const {promptPhase:phase, promptRole:role} = box.dataset;
    const reviewer = role.startsWith("reviewer:") ? role.slice("reviewer:".length) : null;
    const label = reviewer ? "Промпт · " + (reviewerName(reviewer)) :
      role === "executor" ? "Промпт исполнителя" : "Промпт ревьюера";
    const key = phase + "/" + role;
    const record = snapshotPrompts?.[phase]?.[role];
    if (!snapshotPrompts) {
      box.replaceChildren(el("small", promptError || (readOnly ? "Снимок инструкций недоступен." : "Загрузка инструкций…"), "graph-note"));
      return;
    }
    box.replaceChildren();
    const input = el("textarea");
    input.dataset.focusKey = "prompt/" + key;
    input.value = pendingPrompts.get(key)?.text ?? record?.text ?? "";
    const hint = el("small", null, "graph-note");
    hint.setAttribute("role", "status");
    input.addEventListener("input", () => {
      if (input.value.trim()) {
        pendingPrompts.set(key, {phase, role, text: input.value});
        hint.textContent = "";
      } else {
        pendingPrompts.delete(key);
        hint.textContent = "Пустая версия не сохраняется. При выходе из поля восстановится последняя сохранённая инструкция.";
      }
      syncPrompts(phase, input);
      schedule(Boolean(input.closest(".editing-phase")));
    });
    input.addEventListener("blur", () => {
      if (!input.value.trim()) input.value = snapshotPrompts?.[phase]?.[role]?.text ?? "";
      hint.textContent = "";
      syncPrompts(phase, input);
    });
    field(box, label, input);
    box.append(hint, el("small", null, "graph-note prompt-version"));
    promptInfo(box, phase, role, record);
  }

  function drawInspector() {
    const phase = draft.phases[selected];
    const title = PHASES.find(([id]) => id === selected)[1];
    inspector.replaceChildren(el("h3", title + " · Инспектор"));
    const back = button("К карте фаз", () => list.querySelector('.graph-node[data-selected="true"]').focus());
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
    const update = (ok = true, rebuildInspector = false) => {
      const focus = rebuildInspector && fields.contains(document.activeElement) && document.activeElement.getAttribute("aria-label");
      changed(ok);
      if (ok && rebuildInspector) {
        drawInspector();
        if (focus) inspector.querySelector('[aria-label="' + CSS.escape(focus) + '"]')?.focus({preventScroll:true});
      }
    };
    if (tab === "phase") {
      inputFor(fields, phase, "enabled", "Фаза включена", {}, changed);
      inputFor(fields, phase, "model", "Модель исполнителя", {choices:activeCatalog, nullable:true}, changed);
      renderSettings(fields, selected, false, update);
      promptField(fields, selected, "executor");
      if (selected === "review") {
        promptField(fields, selected, "reviewer");
        const participants = [...phase.settings.roles];
        if (phase.settings.adversarial) participants.push("adversarial");
        for (const role of participants) {
          promptField(fields, selected, "reviewer:" + role);
        }
      }
    } else renderGate(fields, selected, false, update);
  }
  function updateGateParticipants(gate, reviewers, human, update) {
    gate.reviewers = reviewers;
    if (human) gate.mode = reviewers.length ? "hybrid" : "human";
    else gate.mode = reviewers.length ? "agent" : "off";
    update(true, true);
  }
  function renderGateHumanCheckbox(parent, gate, update) {
    checkboxField(parent, "Решение человека", usesHumanReview(gate), checked => {
      updateGateParticipants(gate, usesReviewers(gate) ? gate.reviewers : [], checked, update);
    });
  }
  function phaseGateReviewerBars(id, update, enabled = null) {
    const phase = draft.phases[id], gate = phase.gate;
    const onTimeline = enabled !== null;
    if (!phaseReviewerRoles.has(id)) phaseReviewerRoles.set(id, new Set(gate.reviewers));
    const reviewerRoles = phaseReviewerRoles.get(id);
    for (const role of [...Object.keys(lists.reviewers), ...gate.reviewers, ...Object.keys(gate.reviewer_models ?? {})]) reviewerRoles.add(role);
    const fallback = gate.model ? "По умолчанию · " + (activeCatalog[gate.model] || gate.model) : activeCatalog[""];
    return [...reviewerRoles].map(role => {
      const card = el("li", null, onTimeline ? null : "timeline-reviewer");
      if (onTimeline) positionStep(card, "reviewer:" + role, gateIndents.reviewers);
      const name = reviewerName(role);
      const stateKey = id + "/" + role;
      const checked = usesReviewers(gate) && gate.reviewers.includes(role);
      card.dataset.active = String((enabled ?? phase.enabled) && checked);
      checkboxField(card, name, checked, selected => {
        const selectedReviewers = usesReviewers(gate) ? gate.reviewers : [];
        let reviewers;
        if (selected) {
          reviewers = [...reviewerRoles].filter(value => value === role || selectedReviewers.includes(value));
          openReviewerSettings.add(stateKey);
        } else {
          reviewers = selectedReviewers.filter(value => value !== role);
          openReviewerSettings.delete(stateKey);
        }
        updateGateParticipants(gate, reviewers, usesHumanReview(gate), update);
      });

      const details = el("details", null, onTimeline ? "timeline-disclosure" : "phase-prompts");
      const summary = el("summary", "Настройки");
      summary.setAttribute("aria-label", "Настройки · " + name);
      details.append(summary);
      details.hidden = !checked;
      details.open = checked && openReviewerSettings.has(stateKey);
      details.addEventListener("toggle", () => {
        if (!details.isConnected) return;
        if (details.open) openReviewerSettings.add(stateKey);
        else openReviewerSettings.delete(stateKey);
      });
      const body = onTimeline ? el("div", null, "timeline-settings") : details;
      if (onTimeline) details.append(body);
      reviewerModel(body, gate, role, update, fallback);
      promptField(body, id, "reviewer:" + role);
      card.append(details);
      return card;
    });
  }
  function renderGateMode(fields, id, gate, update) {
    inputFor(fields, gate, "mode", "Режим проверки", {choices:id === "approve" ? APPROVE_GATES : GATES}, () => {
      if (usesReviewers(gate) && !gate.reviewers.length) gate.reviewers = ["judge"];
      update(true, true);
    });
  }
  function renderGateRetries(fields, gate, update) {
    const input = inputFor(fields, gate, "max_retries", "Лимит повторов при отклонении", {}, update);
    input.min = "0"; input.step = "1";
  }
  function renderGate(fields, id, compact, update) {
    const gate = draft.phases[id].gate;
    if (id === "enrich") {
      if (gate.mode !== "off") renderGateRetries(fields, gate, update);
      if (!compact) {
        const blocks = el("ul", null, "timeline-reviewers");
        blocks.setAttribute("aria-label", "Ревьюеры");
        blocks.append(...phaseGateReviewerBars(id, update));
        fields.append(blocks);
        renderGateHumanCheckbox(fields, gate, update);
      }
      return;
    }
    if (!compact) renderGateMode(fields, id, gate, update);
    if (usesReviewers(gate)) {
      listField(fields, gate, "reviewers", "Ревьюеры", lists.reviewers, () => update(true, true));
      inputFor(fields, gate, "model", "Общая модель ревьюеров", {choices:activeCatalog, nullable:true}, update);
      for (const role of gate.reviewers) {
        const settings = draft.phases[id].settings;
        if (compact && id === "review" && (settings.roles.includes(role) || (settings.adversarial && role === "adversarial"))) continue;
        reviewerModel(fields, gate, role, update);
      }
      if (!compact) {
        promptField(fields, id, "reviewer");
        for (const role of gate.reviewers) promptField(fields, id, "reviewer:" + role);
      }
    }
    if (id === "approve" && !compact) {
      fields.append(el("p", "Когда приёмка требуется, человек принимает одно общее решение по всем Story: принять результат или вернуть выбранные Story на доработку.", "graph-note"));
      if (usesReviewers(gate)) {
        fields.append(el("p", "Заключения Pass и Reject — рекомендации. Даже при Reject человек может принять результат.", "graph-note"));
      }
    } else if (id === "architect" && gate.mode === "hybrid") {
      inputFor(fields, gate, "human_condition", "Когда запрашивать решение", {choices:choices.human_condition}, update);
    } else if (gate.mode === "hybrid" && !compact) {
      fields.append(el("p", "После Pass решение человека обязательно.", "graph-note"));
    } else if (gate.mode === "human" && !compact) {
      fields.append(el("p", "Решение человека запрашивается всегда.", "graph-note"));
    }
    if (id !== "approve" && gate.mode !== "off") renderGateRetries(fields, gate, update);
  }

  function drawCompletion() {
    extra.replaceChildren(el("summary", "Завершение и отчёт"));
    const fields = group("После последней фазы");
    fields.disabled = readOnly;
    fields.append(el("p", "Отчёт summary_report.md и учёт расходов включены.", "graph-note"));
    const delivery = currentRun?.delivery;
    if (delivery?.commit) fields.append(el("p", "Итоговый коммит · " + delivery.commit, "graph-note"));
    const mergeInfo = delivery?.merged ? "Изменения задачи слиты в базовую ветку." :
      delivery?.status === "empty" ? "Изменений для коммита нет." :
      delivery?.status === "disabled" ? "Для этого запуска автокоммит выключен." :
      "При включённых Build и автокоммите можно выбрать слияние рабочего дерева задачи в базовую ветку при запуске.";
    fields.append(el("p", mergeInfo, "graph-note"));
    extra.append(fields);
  }

  let sourceGeneration = 0;
  let presets = {};
  let templates = [];
  let proposal = null;
  let selectedSource = "";
  let activeSource = "p/" + draft.preset_name;
  const quick = presetHost && !readOnly ? el("select") : null;
  if (quick) {
    quick.setAttribute("aria-label", "Пресет пайплайна");
    presetHost.append(quick);
  }
  function syncQuick() {
    if (quick) quick.value = Array.from(quick.options).some(o => o.value === activeSource) ? activeSource : "";
  }
  const proposalBox = el("div");
  function sourceError(e) { error.textContent = e.message; }
  function applyConfig(value, source) {
    if (!value?.phases || !PHASES.every(([id]) => value.phases[id])) throw Error("Получен неполный граф");
    draft = workflowDraft(value);
    phaseReviewerRoles.clear();
    timelineSelections.clear();
    activeSource = source ?? "p/" + draft.preset_name;
    syncQuick();
    proposal = null;
    proposalBox.replaceChildren();
    schedule();
    drawMap(); drawInspector(); drawCompletion();
  }
  async function loadTemplates() {
    templates = await api(templatePath);
    renderSources();
  }
  async function applySource(selection) {
    const generation = ++sourceGeneration;
    const value = selection.startsWith("p/") ? presets[selection.slice(2)] :
      await api(templatePath + "&name=" + idPath(selection.slice(2)));
    if (generation !== sourceGeneration) return;
    selectedSource = selection;
    routerRevision++;
    applyConfig(value, selection);
    renderSources();
  }
  const phaseCommands = () => PHASES.map(([id, name]) => ({label:"Фаза · " + name, action:() => selectPhase(id)}));
  function presetCommands() {
    if (readOnly) return [];
    return [...Object.keys(presets).map(key => ({value:"p/" + key,label:presetNames[key] || key, action:() => applySource("p/" + key)})),
      ...templates.map(name => ({value:"t/" + name,label:"Шаблон · " + name, action:() => applySource("t/" + name)})),
      {value:"auto",label:"Auto · подобрать граф", action:() => {
        tools.open = true;
        tools.querySelector("[data-suggest]").click();
        tools.scrollIntoView({block:"nearest"});
      }}];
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
      const selection = selector.value;
      if (!selection) return;
      try {
        await applySource(selection);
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
        activeSource = selectedSource;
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
      if (demo) {
        proposalBox.textContent = "Агент подбирает граф в локальной сессии. В демо можно выбрать пресет или настроить фазы вручную.";
        return;
      }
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
    suggest.dataset.suggest = "";
    router.append(suggest, proposalBox);
    tools.replaceChildren(summary, pool, save, router);
    tools.open = wasOpen;
    if (quick) {
      const custom = option("", "Свой граф");
      custom.disabled = true;
      const commands = presetCommands();
      quick.replaceChildren(custom, ...commands.map(({value,label}) => option(value, label)));
      syncQuick();
      quick.onchange = async () => {
        const choice = commands.find(command => command.value === quick.value);
        if (!choice) return;
        if (choice.value === "auto") syncQuick();
        try { await choice.action(); } catch (e) {
          syncQuick();
          sourceError(e);
        }
      };
    }
  }

  drawMap(); drawCompletion();
  drawInspector();
  if (!readOnly) {
    renderSources();
    api("/presets").then(result => { presets = result; renderSources(); }).catch(sourceError);
    loadTemplates().catch(sourceError);
    api(projectPath + "/prompts").then(result => { snapshotPrompts = result; })
      .catch(e => { promptError = e.message; })
      .finally(() => {
        for (const host of [map, inspector]) host.querySelectorAll(".prompt-record").forEach(renderPrompt);
      });
  }
  return {
    flush, phaseCommands, presetCommands, selectPhase,
    destroy() {
      cancelAnimationFrame(linkFrame);
      layoutObserver.disconnect();
      sourceGeneration++;
      routerRevision++;
      container.removeEventListener("keydown", handleMapKey);
    },
    getConfig: () => clone(draft),
    updateRun(value, events = []) {
      const deliveryChanged = JSON.stringify(currentRun?.delivery) !== JSON.stringify(value?.delivery);
      currentRun = value;
      if (deliveryChanged) drawCompletion();
      let completed;
      returned = null;
      repeated.clear();
      passed.clear();
      pendingRework.clear();
      for (const event of events) {
        if (event.phase === "approve" && event.kind === "decision" && event.payload?.action === "rework") {
          const args = event.payload.args ?? {};
          for (const storyId of args.story_ids ?? currentRun.stories.map(story => story.id)) {
            const start = args.return_phases?.[storyId] ?? args.phase ?? "build";
            const index = PHASES.findIndex(([phase]) => phase === start);
            if (index < 0) continue;
            for (const [phase] of PHASES.slice(index, -1)) {
              if (!pendingRework.has(phase)) pendingRework.set(phase, new Set());
              pendingRework.get(phase).add(storyId);
            }
          }
        }
        if (event.kind === "phase_completed") {
          completed = event;
          if (!passed.has(event.phase)) passed.set(event.phase, new Set());
          passed.get(event.phase).add(event.story_id ?? null);
          pendingRework.get(event.phase)?.delete(event.story_id);
        }
        if (event.kind === "transition") passed.get(event.phase)?.delete(event.story_id ?? null);
        if (event.kind !== "transition" || !completed) continue;
        const sameStory = event.story_id === completed.story_id;
        const approvalRework = completed.phase === "approve" && completed.story_id == null;
        if (!sameStory && !approvalRework) { completed = null; continue; }
        const from = PHASES.findIndex(([id]) => id === completed.phase);
        const to = PHASES.findIndex(([id]) => id === event.phase);
        if (to >= 0 && to === from) repeated.add(event.phase);
        if (to >= 0 && to < from) {
          returned = {from:PHASES[from], to:PHASES[to], story:event.story_id};
          for (const [phase] of PHASES.slice(to, from + 1)) {
            passed.get(phase)?.delete(phase === "approve" ? null : event.story_id ?? null);
          }
        }
        completed = null;
      }
      recentTransition.hidden = !returned;
      recentTransition.textContent = returned ? ["Последний возврат", returned.from[1] + " → " + returned.to[1], returned.story].filter(Boolean).join(" · ") : "";
      drawMap();
    },
  };
}

