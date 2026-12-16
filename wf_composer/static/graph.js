import {drawRunMarkers,markerLegend} from "./run-markers.js";
import {icon, confirmAction} from "./shell.js";
import {mountPhaseHelp} from "./phase-help.js";
import {requiresBuild as dependants, isEnabled} from "./transition-plan.js";
import {mountTransitionContext} from "./transition-context.js";
import {modelSettings} from "./model-settings.js";
import {modelOptions} from "./connections.js";

const PHASES = [
  ["enrich", "Enrich", "Бриф и контекст"], ["architect", "Architect", "Системный дизайн"],
  ["plan", "Plan", "Планирование"], ["test_first", "Test-First", "Тесты до кода"],
  ["build", "Build", "Реализация"], ["verify", "Verify", "Проверки"],
  ["review", "Review", "Ревью кода"], ["approve", "Approve", "Приёмка"],
];
const GATES = {off: "Без проверки", agent: "Агент", human: "Человек", hybrid: "Агент + человек"};
const APPROVE_GATES = {off: "Без заключений агентов", agent: "Заключение агента", human: "Человек", hybrid: "Заключение агента + человек"};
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
    if (options.nullable) {
      input.dataset.modelChoice = "";
      modelOptions(input,choices,value);
    } else {
      for (const [v, label] of Object.entries(choices)) input.append(option(v, label));
      if (value != null && !Object.hasOwn(choices, value)) input.append(option(value, String(value)));
      input.value = value ?? "";
    }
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
  input.dataset.setting = key;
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
  adaptive_rounds: "Один раунд для небольших правок с успешными тестами",
  clean_runs_required: "Чистых раундов подряд", threshold_verdict: "При превышении порога",
  thresholds: "Пороги качества", cyclomatic: "Цикломатическая сложность", cognitive: "Когнитивная сложность",
  duplication: "Дублирование, %", crap: "Индекс CRAP", condition: "Участие человека", triggers: "Условия эскалации",
  auto_commit: "Автокоммит после успешного завершения", report: "Формировать отчёт",
};
const choices = {
  depth: {adaptive: "Авто · только существенные вопросы (0–3)", short: "Короткий · 1–3 вопроса", medium: "Средний · 5–7 вопросов", edge_cases: "До разбора крайних случаев"},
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
const presetNames = {fast: "Лёгкий · Fast Track", standard: "Средний · Standard SDD", deep: "Сложный · Deep Engineering", review: "Только Review"};
const decompositionMode = settings => settings.decomposition_mode ?? (settings.auto_slice ? "auto" : "existing");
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
const executionTitles = {
  enrich:"Сбор контекста", architect:"Проектирование", plan:"Подготовка плана", test_first:"Подготовка тестов",
  build:"Изменения в коде", verify:"Проверки кода", review:"Ревью кода", approve:"Условия приёмки",
};

function positionStep(bar, key, indent) {
  bar.dataset.step = key;
  bar.style.setProperty("--indent", indent + "%");
  return bar;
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

export function reviewGuidance(config, run) {
  const {build, verify, review} = config.phases;
  if (!review.enabled) return "Фаза Review выключена.";
  if (!build.enabled) {
    const manual = review.settings.roles.length ? "" : " Потребуется ручная проверка.";
    return "Review проверяет текущий код проекта в режиме чтения. Замечания попадут в отчёт без автоматических исправлений." + manual;
  }
  const active = run?.story_id && ["running", "waiting"].includes(run.status);
  const left = run?.corrections_left ?? build.settings.max_corrections;
  const route = verify.enabled ? "Build → Verify → Review" : "Build → Review";
  const story = active ? run.story_id + " · " : "";
  const allowance = active ? "Осталось исправлений" : "Лимит исправлений на Story";
  let text = story + (left ? "Дефект → " + route : "Дефект → решение человека") +
    ". " + allowance + " · " + left + (verify.enabled ? " (общий для Verify и Review)." : ".");
  if (review.gate.mode !== "off") {
    const retries = run?.review_retries_left ?? review.gate.max_retries;
    const label = active && run.phase === "review" ? "Осталось повторов" : "Лимит повторов";
    text += "\nОтказ на выходе → " + (retries ? "повтор Review" : "решение человека") +
      ". " + label + " · " + retries + ".";
  }
  return text;
}

function defectBar(caption, config) {
  const limit = config.phases.build.settings.max_corrections;
  const detail = limit ? "Дефект → Build · лимит " + limit : "Дефект → решение человека";
  const bar = returnBar(caption, detail, limit ? "build" : null, "defect");
  bar.dataset.limitHint = "Лимит исправлений общий для Verify и Review одной Story. После исчерпания человек может добавить попытки" +
    (config.phases.architect.enabled ? " или вернуть Story в Architect." : ".");
  return bar;
}

// The engine checks the phase output before Plan decomposition and Review's clean-round count.
function timelineSteps(id, config) {
  if (id === "commit") return [positionStep(timelineBar("Итоговый коммит"), "commit", 0)];
  const {settings, gate} = config.phases[id];
  const judge = usesReviewers(gate) && gate.reviewers.includes("judge");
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
      if (settings.cfg && judge) add("scope_graph", "Судья · границы тестов", "cfg");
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
      if (settings.adversarial && (settings.roles.length || config.phases.build.enabled)) add("adversarial", "Adversarial при наличии заключений");
      if (!config.phases.build.enabled) {
        add("verdict", timelineBar("Вердикт ревью", "Замечания → отчёт"));
        break;
      }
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
      if (judge) add("scope_hierarchy", "Судья · объём Story", "decomposition_mode");
      add("decomposition_approval", "Согласование разбиения", "decomposition_mode");
    }
  }
  if (id === "review" && settings.clean_runs_required > 1) {
    const adaptive = settings.adaptive_rounds && config.phases.build.enabled && config.phases.verify.enabled;
    add("clean_runs_required", returnBar("Чистых раундов подряд · " + settings.clean_runs_required,
      adaptive ? "Для небольшой проверенной правки · 1" : "Повтор до набора серии", id, "clean"));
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
    if (key === "triggers") input.dataset.setting = v;
    input.addEventListener("change", () => {
      object[key] = input.checked ? [...object[key], v] : object[key].filter(item => item !== v);
      onChange();
    });
    field(box, caption, input);
  }
  parent.append(box);
}

function modelChoices(models) {
  const result = {"": "Модель окружения", "cli/default":"Codex CLI · По умолчанию"};
  const entries = Array.isArray(models) ? models : models?.models ?? [];
  for (const item of entries) {
    const id = typeof item === "string" ? item : item.id ?? item.slug ?? item.model;
    if (id) result[id] = typeof item === "string" ? item : item.display_name || id;
    if (item.default) result[""] = "Авто · Pi · " + id.split("/").at(-1);
  }
  return result;
}

export function mountGraph(container, {task, config, api, onSave, projectId, run = null, runs = [], models = [], preview = false, demo = false,
  storiesPanel = null, presetHost = null, libraryHost = null, completionHost = null, onSelectPhase = null,
  onSelectStory = null, onEditHierarchy = null}) {
  let draft = workflowDraft(config);
  let currentRun = run, runEvents = [];
  let returned = null;
  const repeated = new Set();
  const passed = new Map();
  const completedStories = new Map();
  const pendingRework = new Map();
  const expandedQueues = new Map();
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
  let selected = PHASES.some(([id]) => id === run?.phase) ? run.phase : effectivePhases()[0]?.[0] ?? "enrich";
  let revision = 0;
  let written = 0;
  let saving = null;
  let timer;
  let routerRevision = 0;
  let snapshotPrompts = run?.prompts ?? run?.prompt_snapshot ?? null;
  let promptError = "";
  let pendingPrompts = new Map();
  let activeCatalog = modelChoices(models);
  let modelData = models;
  const refreshModel = new WeakMap();
  function attachSettings(select, id, recipient, role, update) {
    refreshModel.set(select, modelSettings({select, phases:draft.phases, id, recipient, role,
      catalog:()=>Array.isArray(modelData) ? modelData : modelData?.models || [], update, opened:openPhaseSettings}));
  }
  function executorModel(parent,id,update,hideCaption=false) {
    const select = inputFor(parent,draft.phases[id],"model","Модель исполнителя",
      {choices:activeCatalog,nullable:true,hideCaption},ok=>{
        refreshModel.get(select)(true);
        update(ok);
      });
    attachSettings(select,id,"executor",null,update);
  }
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
  const extra = el("details", null, "graph-extra");
  const tools = el("details", null, "graph-extra");
  const svg = name => document.createElementNS("http://www.w3.org/2000/svg", name);
  const returnDefs = svg("defs"), arrow = svg("marker"), tip = svg("path");
  const returnArrowId = "phase-return-" + crypto.randomUUID();
  arrow.id = returnArrowId;
  for (const [key, value] of Object.entries({viewBox:"0 0 6 6", refX:6, refY:3,
    markerWidth:6, markerHeight:6, orient:"auto", markerUnits:"userSpaceOnUse"})) arrow.setAttribute(key, value);
  tip.setAttribute("d", "M0 0 L6 3 L0 6 Z");
  tip.setAttribute("fill", "context-stroke");
  arrow.append(tip);
  returnDefs.append(arrow);
  let linkFrame = 0;
  function queueLinks() {
    if (!linkFrame) linkFrame = requestAnimationFrame(updateReturnLinks);
  }
  const layoutObserver = new ResizeObserver(queueLinks);
  const storyFlow = el("div", null, "fanout-info");
  const flowTitle = el("strong");
  const flowDetail = el("small");
  const flowIcon = el("span", "⑂", "flow-icon");
  flowIcon.setAttribute("aria-hidden", "true");
  storyFlow.append(flowIcon, flowTitle, flowDetail);
  const legend=markerLegend();
  legend.hidden=true;
  storyFlow.append(legend);
  const mapHeading = el("div", null, "graph-heading");
  const diagram = el("section", null, "workflow-diagram");
  diagram.setAttribute("aria-label", "Схема воркфлоу");
  const timelineViewport = el("div", null, "timeline-viewport");
  const canvas = el("div", null, "workflow-canvas");
  const route = el("ol", null, "workflow-route");
  const phaseHelp = mountPhaseHelp(route);
  route.setAttribute("aria-label", "Порядок выполнения");
  const returns = svg("svg");
  returns.classList.add("workflow-returns");
  returns.setAttribute("aria-hidden", "true");
  returns.setAttribute("preserveAspectRatio", "none");
  function updateReturnLinks() {
    linkFrame = 0;
    const box = returns.getBoundingClientRect();
    if (!box.width || !box.height) return;
    returns.setAttribute("viewBox", [0, 0, box.width, box.height].join(" "));
    const paths = [];
    for (const source of route.querySelectorAll("[data-return-to]")) {
      const target = route.querySelector('[data-lane="' + source.dataset.returnTo + '"] .workflow-steps > li:not([data-active=false])');
      if (!target) continue;
      const from = source.getBoundingClientRect(), to = target.getBoundingClientRect();
      const kind = source.dataset.returnKind;
      const startX = from.left - box.left, endX = to.left - box.left;
      const targetLeft = target.closest("[data-lane]").querySelector("h4").getBoundingClientRect().left - box.left;
      const rail = targetLeft - (kind === "gate" ? 3 : 9) * zoom;
      const startY = from.top + from.height / 2 - box.top;
      const endY = to.top + to.height / 2 - box.top + (kind === "clean" ? 4 * zoom : 0);
      const path = svg("path");
      path.setAttribute("d", `M ${startX} ${startY} H ${rail} V ${endY} H ${endX}`);
      path.setAttribute("marker-end", "url(#" + returnArrowId + ")");
      path.dataset.kind = kind;
      paths.push(path);
    }
    returns.replaceChildren(returnDefs, ...paths);
  }
  layoutObserver.observe(canvas);
  layoutObserver.observe(route);
  route.addEventListener("toggle", queueLinks, true);
  const emptyRoute = el("p", "Нет участвующих фаз", "graph-note");
  const omitted = el("p", null, "workflow-omitted graph-note");
  canvas.append(route, returns, emptyRoute);
  timelineViewport.append(canvas);
  const transition = mountTransitionContext({api,taskId,demo,runs,onSelectStory,draft:()=>draft,
    modelWindow:id=>(Array.isArray(modelData) ? modelData : modelData?.models || []).find(m=>m.id===id)?.context_window,
    onChange:()=>markChanged(true,true), onClose:()=>setContextOpen(false),
    pending:()=>Array.from(pendingPrompts.values())});
  const context = transition.panel;
  const side = el("div",null,"phase-side");
  const rail = button("Контекст",()=>setContextOpen(true));
  rail.className = "context-rail";
  rail.setAttribute("aria-label","Открыть контекст фазы");
  side.append(rail,context);

  function syncContext() {
    rail.hidden = !context.hidden;
    canvas.style.setProperty("--side-width", context.hidden ? "3rem" : "var(--context-width)");
  }
  function setContextOpen(open) {
    if (open) transition.open(editingPhase);
    else transition.close();
    syncContext();
    centeredLane = null;
    positionContext();
    (open ? context.querySelector(".context-close") : rail).focus({preventScroll:true});
    if (map.clientWidth <= 790) side.scrollIntoView({block:"nearest"});
    queueLinks();
  }
  const track = el("div", null, "workflow-track");
  track.append(timelineViewport);
  diagram.append(track, omitted);
  const telemetry = container.closest("main")?.querySelector(".command-telemetry");
  let mapTop = 0, centeredLane, centeredWidth;
  // The horizontal scroller is the sticky containing block, but vertical scrolling belongs to the page.
  function pinPhaseHeaders() {
    const bounds = timelineViewport.getBoundingClientRect();
    const offset = Math.max(0, Math.min(bounds.height, mapTop - bounds.top));
    timelineViewport.style.setProperty("--lane-top", offset / zoom + "px");
  }
  const positionContext = () => {
    mapTop = telemetry && getComputedStyle(telemetry).position === "sticky" ? telemetry.offsetHeight : 0;
    map.style.setProperty("--map-top", mapTop + "px");
    pinPhaseHeaders();
    if (readOnly) {
      if (context.hidden) context.remove();
      else if (context.parentElement !== track) track.append(context);
      return;
    }
    const lane = editingPhase && route.querySelector("[data-editing]");
    if (!lane) return;
    if (map.clientWidth > 790 && (centeredLane !== lane || centeredWidth !== map.clientWidth)) {
      const viewport = timelineViewport.getBoundingClientRect();
      const left = lane.querySelector("h4").getBoundingClientRect().left;
      const right = side.getBoundingClientRect().right;
      const anchor = Math.min(left,(right + left - viewport.width) / 2);
      timelineViewport.scrollLeft += anchor - viewport.left;
    }
    centeredLane = lane;
    centeredWidth = map.clientWidth;
  };
  const contextObserver = new ResizeObserver(positionContext);
  contextObserver.observe(map);
  if (telemetry) contextObserver.observe(telemetry);
  window.addEventListener("scroll", pinPhaseHeaders, {passive:true});
  const phaseCount = el("span", null, "graph-note");
  const mapTools = el("div", null, "graph-map-tools");
  let zoom = 1;
  const resetZoom = button("100%", () => scaleMap(1));
  resetZoom.setAttribute("aria-label", "Сбросить масштаб карты");
  resetZoom.title = "Ctrl/⌘ + колесо — масштаб. Нажмите для возврата к 100%.";
  function scaleMap(next, cursorX = 0, cursorY = 0) {
    if (next === zoom) return;
    const ratio = next / zoom;
    const anchorX = (timelineViewport.scrollLeft + cursorX) * ratio - cursorX;
    zoom = next;
    canvas.style.zoom = String(zoom);
    canvas.style.setProperty("--map-zoom", zoom);
    canvas.style.width = Math.round(zoom * 100) + "%";
    timelineViewport.scrollLeft = anchorX;
    if (cursorY) window.scrollBy(0, cursorY * (ratio - 1));
    pinPhaseHeaders();
    resetZoom.textContent = Math.round(next * 100) + "%";
    queueLinks();
  }
  timelineViewport.addEventListener("wheel", event => {
    if (!(event.ctrlKey || event.metaKey) || !event.deltaY) return;
    event.preventDefault();
    const rect = timelineViewport.getBoundingClientRect();
    const next = Math.max(.6, Math.min(1.8, Math.round((zoom - Math.sign(event.deltaY) * .1) * 10) / 10));
    scaleMap(next, event.clientX - rect.left, event.clientY - rect.top);
  }, {passive:false});
  mapTools.append(phaseCount, resetZoom);
  if (run) {
    const inspectContext = button("Контекст перехода", () => {
      if (context.hidden) transition.open(selected,currentRun);
      else transition.close();
      positionContext();
      inspectContext.setAttribute("aria-expanded",String(!context.hidden));
    });
    inspectContext.setAttribute("aria-expanded","false");
    mapTools.append(inspectContext);
  }
  mapHeading.append(el("h3", "Карта фаз"), mapTools);
  const recentTransition = el("p", null, "graph-note");
  recentTransition.hidden = true;
  const reviewNote = el("p", null, "review-guidance");
  map.append(mapHeading, diagram, storyFlow, reviewNote, recentTransition);
  layout.append(map);
  if (storiesPanel) layout.append(storiesPanel);
  if (preview) {
    const presetTitle = presetNames[draft.preset_name]?.split(" · ").at(-1) ?? draft.preset_name;
    toolbar.append(el("h2", "Предпросмотр · " + presetTitle));
    editor.append(toolbar);
  } else {
    toolbar.append(saveStatus);
    mapTools.prepend(toolbar);
  }
  const settingsBar = el("div", null, "graph-settings-bar");
  (completionHost || settingsBar).append(extra);
  if (!readOnly) (libraryHost || settingsBar).append(tools);
  editor.append(error, layout, settingsBar);
  container.replaceChildren(editor);

  const invalidField = () => map.querySelector(":is(input,select,textarea):invalid");
  function valid() {
    const invalid = invalidField();
    if (!invalid) return true;
    const details = invalid.closest("details");
    if (details) details.open = true;
    invalid.reportValidity();
    return false;
  }
  // A change of mode, model or participants can rebuild the editor. Keep
  // the invalid field mounted and restore the choice until the user fixes it.
  const previousChoices = new WeakMap();
  function guardChoice(event) {
    const input = event.target;
    if (!previousChoices.has(input) || valid()) return;
    if (input.type === "checkbox") input.checked = previousChoices.get(input);
    else input.value = previousChoices.get(input);
    event.stopPropagation();
  }
  map.addEventListener("change", guardChoice, true);
  function beforeUnload(event) {
    event.preventDefault();
    event.returnValue = "";
  }
  function schedule(onClose = false) {
    revision++;
    transition.refresh();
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

  function selectPhase(id, open = true) {
    if (!PHASES.some(([key]) => key === id)) return;
    if (!valid()) return;
    if (open && editingPhase !== id) return togglePhaseEditor(id);
    selected = id;
    if (currentRun && !context.hidden) transition.open(selected,currentRun);
    onSelectPhase?.(id);
    for (const node of diagram.querySelectorAll("[data-phase]")) {
      node.dataset.selected = String(node.dataset.phase === selected);
    }
    if (open) focusPhase(id);
  }
  function storyProgress(id) {
    if (!currentRun?.stories?.length || !["test_first","build","verify","review"].includes(id) ||
        (id === "review" && !draft.phases.build.enabled)) return null;
    const finished = passed.get(id);
    const pending = pendingRework.get(id);
    const accepted = sid => finished?.has(sid) && !pending?.has(sid) &&
      !(currentRun.phase === id && currentRun.story_id === sid && ["running","waiting"].includes(currentRun.status));
    const total = currentRun.stories.length;
    const history = completedStories.get(id);
    const count = currentRun.stories.filter(story => history?.has(story.id)).length;
    return {count, total, allAccepted:currentRun.stories.every(story => accepted(story.id)),
      currentPassed:accepted(currentRun.story_id), repeated:history?.has(currentRun.story_id)};
  }
  function deliveryNode() {
    const result = currentRun?.delivery;
    const build = draft.phases.build.enabled, checked = draft.completion.auto_commit;
    const node = button("", () => {
      if (readOnly || !build || !valid()) return;
      draft.completion.auto_commit = !draft.completion.auto_commit;
      changed();
    });
    node.className = "graph-delivery";
    const title = el("strong", "Commit");
    const state = result?.merged ? "Слито" : result?.commit ? "Коммит " + result.commit.slice(0, 8) :
      result?.status === "empty" ? "Без изменений" : !build ? "Build выключен" : checked ? "Включён" : "Выключен";
    const marker = el("span", checked ? "✓" : "", "check-mark");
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
    return PHASES.filter(([id]) => isEnabled(draft.phases, id));
  }
  async function togglePhaseEditor(id) {
    if (!valid()) return;
    const next = editingPhase === id ? null : id;
    if (editingPhase && !readOnly) {
      try { await flush(); } catch (e) {
        const notice = diagram.querySelector(".timeline-save-error");
        if (notice) notice.textContent = e.message;
        return;
      }
      if (!valid()) return;
    }
    editingPhase = next;
    if (!readOnly) {
      if (next && map.clientWidth > 790) transition.open(next);
      else transition.close();
    }
    drawMap();
    selectPhase(id, false);
    const control = diagram.querySelector('[data-edit-phase="' + id + '"]') ??
      diagram.querySelector('[data-phase="' + id + '"] .phase-title');
    control?.focus({preventScroll:true});
    control?.closest(".graph-node").scrollIntoView({block:"nearest", inline:"nearest"});
    // Keep preceding steps in view if the start of the selected phase already fits.
    const lane = control?.closest("[data-lane]");
    const first = lane?.querySelector(".timeline-group, .workflow-steps > li");
    if (first && map.clientWidth > 790) {
      const top = first.getBoundingClientRect().top - mapTop;
      const header = lane.querySelector("h4").getBoundingClientRect().height;
      const visible = window.innerHeight - mapTop;
      const offset = header + 16 * zoom;
      if (top < header || top > visible * .4) window.scrollBy(0, top - offset);
    }
  }
  function phaseEditButton(id, title) {
    const open = editingPhase === id;
    const control = button("", () => togglePhaseEditor(id));
    control.dataset.editPhase = id;
    control.className = "timeline-edit-button";
    control.title = open ? (readOnly ? "Закрыть настройки " : "Сохранить и закрыть настройки ") + title :
      "Настроить " + title + " на карте";
    control.setAttribute("aria-label", control.title);
    control.setAttribute("aria-expanded", String(open));
    control.append(icon(open ? "x" : "settings-2"));
    return control;
  }
  function phaseEditor(lane, heading, id, title, enabled) {
    const projectReview = lane.hasAttribute("data-project-review");
    const phase = draft.phases[id], {settings, gate} = phase;
    const editorSteps = el(readOnly ? "fieldset" : "div",null,"timeline-editor");
    if (readOnly) {
      editorSteps.disabled = true;
      editorSteps.setAttribute("aria-label", "Настройки " + title);
    }
    lane.append(editorSteps);
    let stages;
    function startStage(kind, name, general = null) {
      const section = el("section", null, "timeline-group");
      section.dataset.stage = kind;
      section.setAttribute("aria-label",name);
      if (kind !== "execution") section.append(el("h5",name,"timeline-stage-title"));
      if (general) section.append(general);
      stages = el("ol", null, "workflow-steps");
      stages.setAttribute("aria-label", name);
      section.append(stages);
      editorSteps.append(section);
    }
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
      for (const bar of lane.querySelectorAll(".workflow-steps > li")) {
        const key = bar.dataset.step;
        if (key === "scope_graph") bar.dataset.active = String(enabled && settings.cfg);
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
      } else {
        refreshSteps();
        if (id === "build") {
          for (const key of ["verify", "review"]) {
            const steps = route.querySelector('[data-lane="' + key + '"] .workflow-steps');
            if (steps) steps.replaceChildren(...timelineSteps(key, draft));
          }
          positionRows();
        }
      }
      drawMap(structural);
      if (structural && label) {
        const editedLane = diagram.querySelector("[data-editing]");
        const scope = step ? editedLane?.querySelector('[data-step="' + CSS.escape(step) + '"]') : editedLane;
        scope?.querySelector('[aria-label="' + CSS.escape(label) + '"]')?.focus({preventScroll:true});
      }
    }

    const toggle = button("", () => {
      if (!valid()) return;
      phase.enabled = !phase.enabled;
      update(true, true);
    });
    toggle.className = "timeline-phase-switch";
    toggle.disabled = readOnly || dependants.has(id) && !draft.phases.build.enabled;
    toggle.textContent = !readOnly && toggle.disabled ? "Нужен Build" : phase.enabled ? "Включена" : "Выключена";
    toggle.title = readOnly ? "Настройки доступны только для просмотра" : toggle.disabled ? "Для этой фазы включите Build" : (phase.enabled ? "Выключить " : "Включить ") + title;
    toggle.setAttribute("role", "switch");
    toggle.setAttribute("aria-label", "Фаза " + title);
    toggle.setAttribute("aria-checked", String(enabled));
    heading.append(toggle, phaseEditButton(id, title));

    const execution = el("div", null, "timeline-general");
    if (id === "review" || id === "approve") {
      const note = id === "approve" ? "Решение принимает человек. Промпты для рекомендаций доступны в проверке результата." :
        projectReview ? "Проверка текущих файлов проекта без изменения кода. Промпт и модель выбираются для каждого ревьюера." :
        "Промпт и модель выбираются для каждого ревьюера.";
      execution.append(el("p", note, "graph-note"));
    } else {
      executorModel(execution,id,update,true);
      const executor = disclosure(execution, "executor", "Промпт");
      executor.previousElementSibling.dataset.help = "Определяет работу агента на этой фазе. Общие правила проекта загружаются отдельно из AGENTS.md.";
      promptField(executor, id, "executor");
    }
    if (dependants.has(id) && !draft.phases.build.enabled) {
      execution.append(el("p", "Фаза выполняется при включённом Build.", "graph-note"));
    }
    const notice = el("span", null, "timeline-save-error");
    notice.setAttribute("role", "alert");
    execution.append(notice);
    startStage("execution", projectReview ? "Ревью проекта" : executionTitles[id], execution);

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
        if (usesReviewers(gate) && gate.reviewers.includes("judge")) add("scope_graph", "Судья · границы тестов", settings.cfg, "cfg");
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
            reviewerModel(body, id, role, update);
            promptField(body, id, "reviewer:" + role);
          }
        }
        if (!projectReview) settingsStep("thresholds", "Пороги качества", ["thresholds", "threshold_verdict"]);
        add("verdict", projectReview ? "Замечания → отчёт" : "Вердикт ревью");
        break;
      }
      case "approve":
        settingsStep("condition", "Условия приёмки",
          settings.condition === "any_trigger" ? ["condition", "triggers"] : ["condition"]);
        break;
    }

    startStage("gate", id === "approve" ? "Заключения агентов" : "Проверка результата");
    if (gate.mode !== "off" || id === "review" || id === "approve") {
      const gateBar = add("gate", null, gate.mode !== "off");
      const caption = id === "approve" ? "Порядок приёмки" : usesReviewers(gate) || id === "review" ?
        "Параметры проверки" : "Повтор при отклонении";
      const fields = disclosure(gateBar, "gate", caption);
      if (usesReviewers(gate) || id === "review") renderReviewerDefaults(fields, id, gate, update);
      if (id !== "approve" && gate.mode !== "off") renderGateRetries(fields, gate, update);
      if (id === "approve") approvalGuidance(fields, gate);
    }
    stages.append(...phaseGateReviewerBars(id, update, enabled));
    if (id === "approve") {
      startStage("finish", "Итоговое решение");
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
      startStage("finish", "Разбиение задачи");
      const body = disclosure(add("decomposition_mode", null, mode !== "existing"), "decomposition_mode", "Декомпозиция");
      renderDecomposition(body, settings, update);
      if (usesReviewers(gate) && gate.reviewers.includes("judge")) add("scope_hierarchy", "Судья · объём Story", mode === "auto", "decomposition_mode");
      add("decomposition_approval", "Согласование разбиения", mode === "auto", "decomposition_mode");
    }
    if (id === "review") {
      startStage("finish", "Завершение ревью");
      const body = settingsStep("clean_runs_required", "Чистые раунды");
      if (draft.phases.build.enabled && draft.phases.verify.enabled && "adaptive_rounds" in settings) {
        renderSetting(body, id, "adaptive_rounds", update);
        body.append(el("small","Для одной Story с заменой одной строки кода и без сигналов риска. Все выбранные роли сохраняются.", "graph-note"));
      }
    }
    refreshSteps();
  }
  function phaseHeading(id, title, name, skipped = false) {
    const heading = el(skipped ? "span" : "h4", null, "graph-node");
    const phase = draft.phases[id];
    const blocked = dependants.has(id) && !draft.phases.build.enabled;
    const enabled = phase.enabled && !blocked;
    const current = currentRun?.phase === id && ["running", "waiting"].includes(currentRun.status);
    const progress = enabled && !skipped ? storyProgress(id) : null;
    const complete = progress ? progress.allAccepted :
      passed.get(id)?.has(null) && !pendingRework.get(id)?.size;
    const state = current ? currentRun.status : !enabled ? "off" : complete ? "past" : "on";
    if (state === "past") heading.dataset.progress = "passed";
    if (progress?.currentPassed && !current) heading.dataset.storyPassed = "";
    heading.dataset.phase = id;
    heading.dataset.state = state;
    heading.dataset.selected = String(selected === id);
    const inspect = button(title, () => selectPhase(id));
    inspect.setAttribute("aria-expanded",String(editingPhase === id));
    inspect.className = "phase-title";
    inspect.title = [name, phase.model || "Модель окружения",
      (id === "approve" ? APPROVE_GATES : GATES)[phase.gate.mode]].join(" · ");
    inspect.setAttribute("aria-label", "Открыть настройки " + title);
    heading.append(inspect);
    if (!readOnly && editingPhase !== id) heading.append(phaseEditButton(id, title));
    if (blocked && skipped) heading.append(el("small", "Пропуск · Build выключен"));
    if (currentRun && enabled) {
      const status = {running:"Выполняется", waiting:"Ожидает решения", past:"Фаза пройдена"};
      if (progress) {
        const {count,total} = progress;
        const text = count + " из " + total + " Story";
        const track = el("span", null, "phase-meter");
        track.setAttribute("role","progressbar");
        track.setAttribute("aria-label", title + " · Пройдено Story");
        track.setAttribute("aria-valuemin","0");
        track.setAttribute("aria-valuemax",String(total));
        track.setAttribute("aria-valuenow",String(count));
        track.setAttribute("aria-valuetext",text);
        heading.style.setProperty("--story-progress", (100 * count / total) + "%");
        heading.dataset.storyCount = String(count);
        heading.append(track, el("small",text,"phase-count"));
      }
      if (status[state] && (current || !progress)) {
        const paused = state === "waiting" && currentRun.decision?.kind === "manual_pause";
        const rework = state === "running" && progress?.repeated;
        const indicator = el("small", paused ? "На паузе" : rework ? "Повтор · "+currentRun.story_id : status[state], "phase-status");
        if (paused) indicator.dataset.paused = "";
        heading.append(indicator);
      }
      if (repeated.has(id)) heading.append(el("small", "↺ Повтор фазы в этом запуске", "graph-actual-repeat"));
      if (returned?.from[0] === id) heading.append(el("small", "↩ Возврат в " + returned.to[1], "graph-actual-return"));
    }
    return heading;
  }
  function positionRows() {
    // All phases share one time axis, including the expanded editor and its optional steps.
    let row = 2;
    for (const step of route.querySelectorAll(".timeline-editor, .workflow-lane > .workflow-steps > li")) {
      if (step.classList.contains("timeline-editor")) side.style.setProperty("--row",row);
      step.style.setProperty("--row", row++);
    }
    route.style.setProperty("--end-row", row);
    phaseHelp.refresh();
  }
  function drawDiagram(enabledPhases) {
    const focused = route.contains(document.activeElement) && document.activeElement.closest(".run-marker,.queue-toggle");
    const enabledIds = new Set(enabledPhases.map(([id]) => id));
    const lanes = PHASES.filter(([id]) => enabledIds.has(id) || id === editingPhase);
    if (draft.phases.build.enabled && draft.completion.auto_commit) lanes.push(["commit", "Commit"]);
    canvas.style.setProperty("--lane-count", Math.max(1, lanes.length));
    canvas.classList.toggle("editing-phase", Boolean(editingPhase));
    const editingIndex = lanes.findIndex(([id]) => id === editingPhase);
    const columns = lanes.map(([id]) => id === editingPhase ? "minmax(22rem, 2fr)" : "minmax(0, 1fr)");
    if (readOnly) canvas.style.setProperty("--side-width","0px");
    if (editingIndex >= 0 && !readOnly) {
      syncContext();
      columns.splice(editingIndex + 1, 0, "var(--side-width)");
    }
    route.style.setProperty("--lane-columns", columns.join(" "));
    route.replaceChildren(...lanes.map(([id, title, name], index) => {
      const lane = el("li", null, "workflow-lane");
      lane.dataset.lane = id;
      if (id === "review" && !draft.phases.build.enabled) lane.dataset.projectReview = "";
      lane.style.setProperty("--column", index + 1 + Number(!readOnly && editingIndex >= 0 && index > editingIndex));
      const inlineEditor = id === editingPhase;
      const heading = id === "commit" ? el("h4", title) : phaseHeading(id, title, name);
      lane.append(heading);
      if (inlineEditor) {
        lane.dataset.editing = "";
        lane.dataset.active = String(enabledIds.has(id));
      }
      if (id === "review" && !inlineEditor) {
        const trigger = draft.phases.review.settings.trigger;
        if (trigger === "manual" || (trigger === "pre_commit" && draft.phases.build.enabled)) {
          heading.append(el("small", choices.trigger[trigger]));
        }
      }
      if (inlineEditor) {
        phaseEditor(lane, heading, id, title, lane.dataset.active === "true");
        if (!readOnly) lane.append(side);
      }
      else {
        const steps = el("ol", null, "workflow-steps");
        steps.setAttribute("aria-label", "Этапы " + title);
        steps.append(...timelineSteps(id, draft));
        lane.append(steps);
      }
      return lane;
    }));
    positionRows();
    if (currentRun) drawRunMarkers(route,currentRun,runEvents,expandedQueues,queueLinks);
    if (focused) {
      const match = [...route.querySelectorAll(".run-marker,.queue-toggle")].find(node =>
        node.dataset.id === focused.dataset.id && node.dataset.kind === focused.dataset.kind &&
        node.dataset.reference === focused.dataset.reference && node.dataset.queue === focused.dataset.queue);
      match?.focus({preventScroll:true});
    }
    route.hidden = !lanes.length;
    emptyRoute.hidden = Boolean(lanes.length);
    const skipped = PHASES.filter(phase => !lanes.includes(phase));
    omitted.hidden = !skipped.length;
    omitted.replaceChildren(el("span", "Вне маршрута"),
      ...skipped.map(([id, title, name]) => phaseHeading(id, title, name, true)));
    queueLinks();
  }
  function drawMap(refreshDiagram = true) {
    const enabledPhases = effectivePhases();
    if (refreshDiagram) {
      drawDiagram(enabledPhases);
      positionContext();
      const delivery = storyFlow.querySelector(".graph-delivery");
      const focused = delivery === document.activeElement;
      const next = deliveryNode();
      if (delivery) delivery.replaceWith(next);
      else storyFlow.append(next);
      if (focused) next.focus({preventScroll:true});
    }
    phaseCount.textContent = "Включено фаз · " + enabledPhases.length + " / " + PHASES.length;
    const buildEnabled = draft.phases.build.enabled;
    flowTitle.textContent = buildEnabled ? (draft.phases.plan.enabled ? "Общий план → Story" : "Задача → Story") :
      draft.phases.review.enabled ? "Ревью проекта" : "Build выключен";
    flowDetail.textContent = buildEnabled ? "Story выполняются последовательно в одном рабочем дереве задачи." :
      draft.phases.test_first.enabled ? "Test-First запишет тесты в папку проекта." :
      "Verify, Approve и автокоммит требуют Build.";
    const showMarkers = Boolean(currentRun && route.querySelector(".run-marker"));
    const hasEpic = showMarkers && route.querySelector('.run-marker[data-kind="epic"]');
    legend.hidden = !showMarkers;
    flowDetail.hidden = showMarkers;
    flowIcon.hidden = flowTitle.hidden = showMarkers && !hasEpic;
    flowIcon.textContent = hasEpic ? "◇" : "⑂";
    if (hasEpic) flowTitle.textContent = "Epic";
    reviewNote.hidden = !draft.phases.review.enabled;
    reviewNote.textContent = reviewGuidance(draft, currentRun);
  }
  function focusPhase(id) {
    diagram.querySelector('[data-phase="' + id + '"] .phase-title')?.focus();
  }
  async function handleMapKey(event) {
    if (context.contains(event.target) || event.target.closest(".phase-side")) return;
    if (event.altKey || event.ctrlKey || event.metaKey ||
        event.target.closest("input:not([type=checkbox]),textarea,select,[contenteditable=true]")) return;
    const zone = event.target === container || event.target === map || event.target === timelineViewport;
    const node = event.target.closest("[data-phase],[data-lane]");
    const id = zone ? selected : node?.dataset.phase || node?.dataset.lane;
    if (!id || id === "commit") return;
    const key = event.key.toLowerCase();
    if (["h","l","arrowleft","arrowright"].includes(key)) {
      event.preventDefault();
      const delta = key === "h" || key === "arrowleft" ? -1 : 1;
      const idx = PHASES.findIndex(([phase]) => phase === id);
      const next = PHASES[Math.max(0, Math.min(PHASES.length - 1, idx + delta))][0];
      selectPhase(next, false);
      if (selected === next) focusPhase(next);
    } else if (["j","k","arrowup","arrowdown"].includes(key) && !readOnly) {
      event.preventDefault();
      if (editingPhase !== id) await togglePhaseEditor(id);
      if (editingPhase !== id) return;
      const options = [...diagram.querySelectorAll('[data-editing] .workflow-steps :is(input[type=checkbox],summary)')]
        .filter(control => control.getClientRects().length);
      const index = options.indexOf(event.target);
      const delta = key === "j" || key === "arrowdown" ? 1 : -1;
      const next = Math.max(-1, Math.min(options.length - 1, index + delta));
      if (options[next]) options[next].focus();
      else focusPhase(id);
    } else if (key === "g" && !readOnly) {
      event.preventDefault();
      if (!valid()) return;
      if (dependants.has(id) && !draft.phases.build.enabled) return;
      if (editingPhase !== id) await togglePhaseEditor(id);
      if (editingPhase !== id) return;
      const gate = draft.phases[id].gate;
      const modes = Object.keys(GATES);
      gate.mode = modes[(modes.indexOf(gate.mode) + 1) % modes.length];
      ensureReviewer(gate);
      openPhaseSettings.add(id + "/gate");
      changed();
      const summary = diagram.querySelector('[data-editing] [data-step=gate] summary');
      if (summary) summary.focus();
      else focusPhase(id);
    } else if (zone || event.target.matches(".phase-title")) {
      if (key === " " && !readOnly) {
        event.preventDefault();
        if (editingPhase === id) diagram.querySelector(".timeline-phase-switch")?.click();
        else {
          if (!valid() || (dependants.has(id) && !draft.phases.build.enabled)) return;
          draft.phases[id].enabled = !draft.phases[id].enabled;
          changed();
          selectPhase(id, false);
        }
        focusPhase(id);
      } else if (key === "enter" && zone) {
        event.preventDefault();
        selectPhase(id);
      }
    }
  }
  container.addEventListener("keydown", handleMapKey);
  function markChanged(ok, onClose = false) {
    if (ok) {
      draft.preset_name = "custom";
      activeSource = "";
      if (quick) quick.value = "";
      tools.querySelectorAll("[data-current]").forEach(card=>delete card.dataset.current);
      schedule(onClose);
    }
    else {
      clearTimeout(timer);
      saveStatus.textContent = "Нужно исправление";
      for (const input of map.querySelectorAll("select, input[type=checkbox]")) {
        previousChoices.set(input, input.type === "checkbox" ? input.checked : input.value);
      }
    }
  }
  function changed(ok = true) {
    markChanged(ok);
    if (ok) drawMap();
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
        input.dataset.setting = k;
        field(box, labels[k] ?? k, input);
      }
      parent.append(box);
    } else {
      const projectTrigger = key === "trigger" && !draft.phases.build.enabled;
      const options = projectTrigger ? {immediate:"Сразу", manual:"Вручную"} : choices[key];
      if (projectTrigger && value === "pre_commit") options.pre_commit = "Сразу · без коммита";
      const input = inputFor(parent, object, key, labels[key] ?? key, {choices:options}, onChange);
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
  function reviewerName(role) {
    if (Object.hasOwn(lists.reviewers, role)) return lists.reviewers[role];
    return role === "adversarial" ? "Adversarial" : role;
  }
  function reviewerModel(parent, id, role, update, atGate = false, fallback = "Наследовать общую модель") {
    const gate = draft.phases[id].gate;
    gate.reviewer_models ??= {};
    if (role in gate.reviewer_models && !Object.hasOwn(gate.reviewer_models, role)) {
      Object.defineProperty(gate.reviewer_models, role, {value: null, writable: true, enumerable: true});
    }
    const input = inputFor(parent, gate.reviewer_models, role, "Модель · " + reviewerName(role),
      {choices:{...activeCatalog, "":fallback}, nullable:true}, ok => {
        // Review can use the same role both in the phase and at its exit.
        const lane = input.closest("[data-editing]");
        for (const other of lane?.querySelectorAll("[data-reviewer-model]") ?? []) {
          if (other.dataset.reviewerModel === role) {
            other.value = input.value;
            refreshModel.get(other)?.(true);
          }
        }
        update(ok);
      });
    input.dataset.reviewerModel = role;
    attachSettings(input,id,(atGate ? "gate:" : "reviewer:") + role,reviewerName(role),update);
  }
  function promptField(parent, phase, role) {
    if (preview) return;
    const box = el("div", null, "prompt-record");
    box.dataset.promptPhase = phase;
    box.dataset.promptRole = role;
    parent.append(box);
    renderPrompt(box);
  }
  function promptRecord(phase, role) {
    const records = snapshotPrompts?.[phase];
    const record = records?.[role];
    if (role.startsWith("reviewer:") && !record?.version) {
      const common = pendingPrompts.get(phase + "/reviewer") ?? records?.reviewer;
      if (common && (!record || common.version !== 0)) return {...common, inherited:true};
    }
    return record;
  }
  function syncPrompts(phase, edited = null) {
    for (const box of map.querySelectorAll('[data-prompt-phase="' + phase + '"]')) {
      const input = box.querySelector("textarea");
      if (!input) continue;
      const role = box.dataset.promptRole;
      const record = promptRecord(phase, role);
      const sameRole = edited && edited.closest(".prompt-record").dataset.promptRole === role;
      if (input !== edited && (sameRole || input !== document.activeElement)) {
        input.value = sameRole ? edited.value : pendingPrompts.get(phase + "/" + role)?.text ?? record?.text ?? "";
      }
      promptInfo(box, phase, role, record);
    }
  }
  function promptInfo(box, phase, role, record) {
    const pending = pendingPrompts.has(phase + "/" + role);
    const info = readOnly ? "Инструкция на момент старта" :
      pending ? "Изменения для следующих запусков" :
      record?.inherited ? "Общая инструкция ревьюеров" :
      record?.version === 0 ? "Встроенная инструкция" : "Инструкция проекта для следующих запусков";
    box.querySelector(".prompt-version").textContent = info + (record?.version ? " · версия " + record.version : "");
  }
  function renderPrompt(box) {
    const {promptPhase:phase, promptRole:role} = box.dataset;
    const reviewer = role.startsWith("reviewer:") ? role.slice("reviewer:".length) : null;
    const label = reviewer ? "Промпт · " + (reviewerName(reviewer)) :
      role === "executor" ? "Промпт исполнителя" : "Промпт ревьюера";
    const key = phase + "/" + role;
    const record = promptRecord(phase, role);
    if (!snapshotPrompts) {
      box.replaceChildren(el("small", promptError || (readOnly ? "Снимок инструкций недоступен." : "Загрузка инструкций…"), "graph-note"));
      return;
    }
    box.replaceChildren();
    const input = el("textarea");
    input.rows = 7;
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
      if (!input.value.trim()) input.value = promptRecord(phase, role)?.text ?? "";
      hint.textContent = "";
      syncPrompts(phase, input);
    });
    field(box, label, input);
    box.append(hint, el("small", null, "graph-note prompt-version"));
    promptInfo(box, phase, role, record);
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
  function phaseGateReviewerBars(id, update, enabled) {
    const phase = draft.phases[id], gate = phase.gate;
    if (!phaseReviewerRoles.has(id)) phaseReviewerRoles.set(id, new Set(gate.reviewers));
    const reviewerRoles = phaseReviewerRoles.get(id);
    for (const role of [...Object.keys(lists.reviewers), ...gate.reviewers, ...Object.keys(gate.reviewer_models ?? {})]) reviewerRoles.add(role);
    const fallback = gate.model ? "По умолчанию · " + (activeCatalog[gate.model] || gate.model) : activeCatalog[""];
    return [...reviewerRoles].map(role => {
      const card = el("li");
      positionStep(card, "reviewer:" + role, gateIndents.reviewers);
      const name = reviewerName(role);
      const stateKey = id + "/" + role;
      const checked = usesReviewers(gate) && gate.reviewers.includes(role);
      card.dataset.active = String(enabled && checked);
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

      const details = el("details", null, "timeline-disclosure");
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
      const body = el("div", null, "timeline-settings");
      details.append(body);
      if (id === "enrich" && role === "judge") {
        inputFor(body, phase.settings, "scope_decider", "Спорные требования",
          {choices:{agent:"Решает Судья",human:"Решаю я"}}, update);
        body.append(el("small","Судья проверит дополнения к ТЗ. Решения по каждому пункту сохранятся в журнале. Согласование всей фазы настраивается отдельно.", "graph-note"));
      }
      reviewerModel(body, id, role, update, true, fallback);
      promptField(body, id, "reviewer:" + role);
      card.append(details);
      return card;
    });
  }
  function ensureReviewer(gate) {
    if (usesReviewers(gate) && !gate.reviewers.length) gate.reviewers = ["judge"];
  }
  function renderGateRetries(fields, gate, update) {
    const input = inputFor(fields, gate, "max_retries", "Лимит повторов при отклонении", {}, update);
    input.min = "0"; input.step = "1";
  }
  function renderReviewerDefaults(fields, id, gate, update) {
    inputFor(fields, gate, "model", "Общая модель ревьюеров", {choices:activeCatalog, nullable:true},
      ok => {
        for (const other of (fields.closest("[data-editing]")).querySelectorAll("[data-reviewer-model]")) {
          if (!other.value) refreshModel.get(other)?.(true);
        }
        update(ok, true);
      });
    promptField(fields, id, "reviewer");
  }
  function approvalGuidance(fields, gate) {
    fields.append(el("p", "При приёмке человек принимает одно общее решение по всем Story. Можно принять результат или вернуть выбранные Story на доработку.", "graph-note"));
    if (usesReviewers(gate)) {
      fields.append(el("p", "Заключения Pass и Reject — рекомендации. Даже при Reject человек может принять результат.", "graph-note"));
    }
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
  let activeSource = draft.preset_name?.startsWith("Шаблон · ") ? "t/" + draft.preset_name.slice(9) : "p/" + draft.preset_name;
  let selectedSource = activeSource;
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
    if (source?.startsWith("t/")) draft.preset_name = "Шаблон · " + source.slice(2);
    const active = effectivePhases();
    if (active.length && !active.some(([id]) => id === selected)) {
      selected = active[0][0];
      onSelectPhase?.(selected);
    }
    if (editingPhase && !active.some(([id]) => id === editingPhase)) {
      editingPhase = null;
      transition.close();
    }
    phaseReviewerRoles.clear();
    timelineSelections.clear();
    activeSource = source ?? "p/" + draft.preset_name;
    syncQuick();
    proposal = null;
    proposalBox.replaceChildren();
    schedule();
    drawMap(); drawCompletion();
  }
  async function loadTemplates() {
    templates = await api(templatePath);
    renderSources();
  }
  async function applySource(selection) {
    if (!valid()) { syncQuick(); return; }
    const generation = ++sourceGeneration;
    const before = revision;
    const value = selection.startsWith("p/") ? presets[selection.slice(2)] :
      await api(templatePath + "&name=" + idPath(selection.slice(2)));
    if (generation !== sourceGeneration) return;
    if (revision !== before) throw Error("Настройки изменились. Выберите шаблон ещё раз.");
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
    const summary = el("summary", libraryHost ? "Выбор конфигурации" : "Пресеты и шаблоны");
    const previousName = tools.querySelector("[data-template-name]")?.value;
    const previousModules = tools.querySelector("[data-modules]")?.value;
    const gallery = el("div",null,"preset-gallery");
    const descriptions = {
      fast:"Короткий брифинг и план в plan.md для точечной задачи.",
      standard:"Исследование кода и планирование по BMAD.",
      deep:"Архитектура, Test-First и приёмка для сложной разработки.",
      review:"Проверка существующего проекта без изменения кода."
    };
    const caption = el("div",null,"preset-caption");
    const close = button("Закрыть",()=>{tools.open=false;});
    close.setAttribute("aria-label","Закрыть выбор конфигурации");
    caption.append(el("strong","Конфигурация запуска"),el("span","Выберите вариант и примените его к текущей задаче."),close);
    const selector = el("select");
    selector.append(option("", "Выберите граф"));
    for (const key of Object.keys(presets)) selector.append(option("p/" + key, presetNames[key] ?? key));
    for (const name of templates) selector.append(option("t/" + name, "Шаблон · " + name));
    selector.value = selectedSource;
    const previewRoute = el("div",null,"preset-route");
    const saved = el("div",null,"preset-saved");
    saved.append(el("strong","Шаблоны проекта"));
    if (!templates.length) saved.append(el("span","Сохраните текущие настройки ниже, чтобы применять их к другим задачам."));
    function routeOf(config) {
      return PHASES.filter(([id])=>isEnabled(config.phases,id)).map(([,name])=>name).join("  →  ") || "Нет активных фаз";
    }
    function highlight() {
      for (const card of [...gallery.children,...saved.querySelectorAll("button")]) {
        card.setAttribute("aria-pressed",String(selector.value===card.dataset.source));
      }
      const choice = selector.value;
      const key = choice.slice(2);
      if (choice.startsWith("t/")) {
        previewRoute.textContent="Загружаем фазы…";
        api(templatePath+"&name="+idPath(key)).then(config=>{
          if (selector.value===choice) previewRoute.textContent=routeOf(config);
        }).catch(e=>{if (selector.value===choice) previewRoute.textContent=e.message;});
      } else previewRoute.textContent = presets[key] ? routeOf(presets[key]) : "Выберите пресет или шаблон проекта";
    }
    function pick(source) {
      const card=button("",()=>{
        selector.value=source;
        selector.dispatchEvent(new Event("change"));
      });
      card.dataset.source=source;
      if (activeSource===source) card.dataset.current="";
      return card;
    }
    for (const name of templates) {
      const chip=pick("t/"+name);
      chip.textContent=name;
      saved.append(chip);
    }
    for (const [key, config] of Object.entries(presets)) {
      const card = pick("p/" + key);
      card.append(el("strong",presetNames[key]?.split(" · ").at(-1) || key),el("small","Фаз · "+PHASES.filter(([id])=>isEnabled(config.phases,id)).length),
        el("span",descriptions[key]));
      gallery.append(card);
    }
    highlight();
    const apply = button("Применить к задаче", async () => {
      const selection = selector.value;
      if (!selection) return;
      try {
        await applySource(selection);
      } catch (e) { sourceError(e); }
    });
    selector.addEventListener("change", () => { selectedSource = selector.value; sourceGeneration++; apply.disabled = !selector.value; highlight(); });
    apply.disabled = !selector.value;
    const pool = el("div",null,"preset-pool");
    field(pool, "Исходная конфигурация", selector);
    apply.className = "primary";
    pool.append(previewRoute,apply);
    const save = group("Сохранить текущий граф как шаблон проекта");
    const name = el("input");
    name.dataset.templateName = "";
    name.value = previousName || "";
    name.placeholder = "Например, Проверка API";
    field(save, "Название шаблона", name);
    const saveButton = button("Сохранить шаблон", async () => {
      const title = name.value.trim();
      if (!title) { name.setCustomValidity("Введите название шаблона"); name.reportValidity(); return; }
      if (templates.includes(title) && !await confirmAction(document.body,"Заменить шаблон?", "В шаблоне «"+title+"» будут сохранены текущие настройки фаз.", "Заменить")) return;
      saveButton.disabled = true;
      try {
        await flush();
        const snapshot = revision;
        await api("/templates", {name:title, project_id:projectId ?? task?.project_id, config:clone(draft)});
        if (name.value.trim() === title) name.value = "";
        if (snapshot === revision) {
          selectedSource = activeSource = "t/" + title;
          draft.preset_name = "Шаблон · " + title;
          schedule();
          await flush();
        }
        await loadTemplates();
        saveStatus.textContent = "Шаблон сохранён";
      } catch (e) { sourceError(e); }
      finally { saveButton.disabled = false; }
    });
    name.addEventListener("input", () => name.setCustomValidity(""));
    save.append(saveButton);
    const router = group("Подбор по постановке");
    const modules = el("input");
    modules.dataset.modules = "";
    modules.value = previousModules || "";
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
          try { applyConfig(proposal.config); selectedSource=activeSource; renderSources(); } catch (e) { sourceError(e); }
        }));
      } catch (e) { proposalBox.replaceChildren(); sourceError(e); }
      finally { suggest.disabled = false; }
    });
    suggest.dataset.suggest = "";
    router.append(suggest, proposalBox);
    const lower = el("div",null,"preset-actions");
    lower.append(save,router);
    tools.replaceChildren(summary, caption, gallery, saved, pool, lower);
    tools.open = wasOpen;
    if (quick) {
      const custom = option("", "Свой граф");
      custom.disabled = true;
      const commands = presetCommands();
      const builtIn = el("optgroup"), saved = el("optgroup");
      builtIn.label = "Пресеты";
      saved.label = "Шаблоны проекта";
      quick.replaceChildren(custom,builtIn);
      if (templates.length) quick.append(saved);
      for (const {value,label} of commands) {
        const host = value.startsWith("p/") ? builtIn : value.startsWith("t/") ? saved : quick;
        host.append(option(value,label));
      }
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
  if (!readOnly) {
    renderSources();
    api("/presets").then(result => { presets = result; renderSources(); }).catch(sourceError);
    loadTemplates().catch(sourceError);
    api(projectPath + "/prompts").then(result => { snapshotPrompts = result; })
      .catch(e => { promptError = e.message; })
      .finally(() => {
        map.querySelectorAll(".prompt-record").forEach(renderPrompt);
        phaseHelp.refresh();
      });
  }
  return {
    flush, phaseCommands, presetCommands, selectPhase, selectContextStory:transition.selectStory,
    updatePrompt(phase, role, record) {
      if (readOnly || !snapshotPrompts) return;
      snapshotPrompts[phase] ??= {};
      snapshotPrompts[phase][role] = record;
      syncPrompts(phase);
      transition.refresh();
    },
    updateModels(models) {
      if (readOnly) return;
      modelData = models;
      const previous = activeCatalog[""];
      activeCatalog = modelChoices(models);
      for (const select of map.querySelectorAll("select[data-model-choice]")) {
        const inherit = select.options[0].text;
        modelOptions(select,inherit === previous ? activeCatalog : {...activeCatalog,"":inherit},select.value);
        refreshModel.get(select)?.();
      }
      transition.refresh();
    },
    destroy() {
      cancelAnimationFrame(linkFrame);
      layoutObserver.disconnect();
      phaseHelp.destroy();
      contextObserver.disconnect();
      window.removeEventListener("scroll", pinPhaseHeaders);
      transition.close();
      route.removeEventListener("toggle", queueLinks, true);
      sourceGeneration++;
      routerRevision++;
      container.removeEventListener("keydown", handleMapKey);
      map.removeEventListener("change", guardChoice, true);
    },
    getConfig: () => clone(draft),
    updateRun(value, events = []) {
      const deliveryChanged = JSON.stringify(currentRun?.delivery) !== JSON.stringify(value?.delivery);
      currentRun = value;
      runEvents = events;
      transition.refreshRun(events);
      if (deliveryChanged) drawCompletion();
      let previousPhase;
      returned = null;
      repeated.clear();
      passed.clear();
      completedStories.clear();
      pendingRework.clear();
      for (const [index,event] of events.entries()) {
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
        // A measurement retry restores the accepted Build snapshot, even if a
        // correction had already started. Only a confirmed decision restores it.
        if (event.kind === "decision" && event.phase === "verify" &&
            ["resume","retry"].includes(event.payload?.action) && event.payload.args?.retry_measurement &&
            completedStories.get("build")?.has(event.story_id)) {
          passed.get("build").add(event.story_id);
        }
        // A rejected attempt also starts a transition, without earning a pass.
        if (event.kind === "phase_completed" || event.kind === "phase_rejected") previousPhase = event;
        if (event.kind === "phase_completed") {
          // The meter counts unique successful visits, even after a return to Build.
          // An intermediate clean Review round is not the final pass.
          const next = events[index+1];
          const anotherRound = event.phase === "review" && next?.kind === "transition" &&
            next.phase === event.phase && next.story_id === event.story_id;
          if (event.story_id != null && !anotherRound) {
            if (!completedStories.has(event.phase)) completedStories.set(event.phase, new Set());
            completedStories.get(event.phase).add(event.story_id);
          }
          if (!passed.has(event.phase)) passed.set(event.phase, new Set());
          passed.get(event.phase).add(event.story_id ?? null);
          pendingRework.get(event.phase)?.delete(event.story_id);
        }
        if (["transition","phase_started","phase_rejected"].includes(event.kind))
          passed.get(event.phase)?.delete(event.story_id ?? null);
        if (event.kind !== "transition" || !previousPhase) continue;
        const sameStory = event.story_id === previousPhase.story_id;
        const approvalRework = previousPhase.phase === "approve" && previousPhase.story_id == null;
        const from = PHASES.findIndex(([id]) => id === previousPhase.phase);
        previousPhase = null;
        if (!sameStory && !approvalRework) continue;
        const to = PHASES.findIndex(([id]) => id === event.phase);
        if (to >= 0 && to === from) repeated.add(event.phase);
        if (to >= 0 && to < from) {
          returned = {from:PHASES[from], to:PHASES[to], story:event.story_id};
          for (const [phase] of PHASES.slice(to, from + 1)) {
            passed.get(phase)?.delete(phase === "approve" ? null : event.story_id ?? null);
          }
        }
      }
      recentTransition.hidden = !returned;
      recentTransition.textContent = returned ? ["Последний возврат", returned.from[1] + " → " + returned.to[1], returned.story].filter(Boolean).join(" · ") : "";
      drawMap();
    },
  };
}

