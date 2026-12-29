import {openKnowledge} from "./knowledge.js";
import {phaseIcons} from "./desktop.js";
import {drawRunMarkers} from "./run-markers.js";
import {factoryStations} from "./factory-stages.js";
import {mountFactoryMap} from "./factory-map.js";
import {appliedReturns, drawReturn, returnLinks, transitionSource} from "./return-links.js";
import {icon, confirmAction} from "./shell.js";
import {mountPhaseHelp} from "./phase-help.js";
import {requiresBuild as dependants, isEnabled, phaseNames, roleNames} from "./transition-plan.js";
import {mountTransitionContext} from "./transition-context.js";
import {modelSettings} from "./model-settings.js";
import {modelOptions} from "./connections.js";

export const INTAKE_STEPS = {
  notifications:"Уведомления", schedule:"Мониторинг", watch_fixes:"Контроль исправлений", rules:"Правила отбора",
  formation:"Формирование задачи", intake_action:"Автозапуск",
};
export function enabledIntakeSteps({phase_enabled,notifications,enabled,mode,watch_fixes}) {
  const inbox=phase_enabled && notifications;
  const schedule=phase_enabled && enabled;
  const formation=inbox || schedule;
  return {notifications:inbox, schedule, watch_fixes:phase_enabled && watch_fixes, rules:inbox, formation, intake_action:formation && mode==="launch"};
}

const PHASES = [
  ["enrich", "Enrich", "Диагностика и контекст"], ["architect", "Architect", "Архитектура решения"],
  ["plan", "Plan", "Планирование"], ["test_first", "Test-First", "Тесты до реализации"],
  ["build", "Build", "Реализация"], ["verify", "Verify", "Проверки проекта"],
  ["review", "Review", "Ревью кода"], ["approve", "Approve", "Приёмка"],
];
const GATES = {off: "Без проверки", agent: "Агент", human: "Человек", hybrid: "Агент + человек"};
const APPROVE_GATES = {off: "Без заключений агентов", agent: "Заключение агента", human: "Человек", hybrid: "Заключение агента + человек"};
const clone = value => structuredClone(value);
const idPath = value => encodeURIComponent(value);
function workflowDraft(config) {
  const draft = clone(config);
  draft.phases.enrich.settings.briefing ??= true;
  draft.phases.verify.settings.update_map ??= false;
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
  enrichment: "Сборка контекста", mermaid: "Создавать диаграммы Mermaid",
  engine: "Движок SDD", decomposition_mode: "Декомпозиция",
  cfg: "Строить карту ветвлений (CFG)", browser_tool: "Доступ к браузеру",
  max_corrections: "Лимит исправлений Build", post_code: "Создавать тесты после реализации",
  directory: "Каталог тестов и линтера", language: "Язык команд проекта", checks: "Команды проверки", trigger: "Когда проводить ревью",
  roles: "Роли ревью", adversarial: "Арбитр · перепроверка замечаний",
  adaptive_rounds: "Один раунд для небольших правок с успешными тестами",
  clean_runs_required: "Чистых раундов подряд", threshold_verdict: "При превышении порога",
  thresholds: "Пороги качества", cyclomatic: "Цикломатическая сложность", cognitive: "Когнитивная сложность",
  duplication: "Дублирование, %", crap: "Индекс CRAP", condition: "Участие человека", triggers: "Условия эскалации",
  auto_commit: "Автокоммит после успешного завершения", report: "Формировать отчёт",
};
const choices = {
  depth: {adaptive: "Авто · только существенные вопросы (0–3)", short: "Короткий · до 3 вопросов", medium: "Средний · до 7 вопросов", edge_cases: "До разбора крайних случаев"},
  respondent: {human: "Человек", ai_panel: "AI-консилиум"},
  enrichment: {auto: "Автоматически", human_edit: "Черновик с правкой человеком"},
  cause_analysis: {off:"Без отдельного этапа",single:"Один исследователь",independent:"Два независимых разбора"},
  engine: {"plan.md": "plan.md", bmad: "BMAD", openspec: "OpenSpec", speckit: "SpecKit", superpowers: "Superpowers"},
  decomposition_mode: {existing: "Готовая иерархия или задача целиком", manual: "Вручную · подтвердить Epic и Story", auto: "Автоматически · предложить разбиение"},
  trigger: {immediate: "После реализации", pre_commit: "Перед коммитом", manual: "Вручную"},
  threshold_verdict: {pass: "Продолжить", reject: "Вернуть на исправление"},
  condition: {always: "Всегда", any_trigger: "При срабатывании условия"},
  human_condition: {always: "Всегда", on_findings: "При замечаниях"},
};
const roles = {security: roleNames.security, correctness: roleNames.correctness, test_completeness: roleNames.test_completeness, architecture_compliance: roleNames.architecture_compliance};
const lists = {
  roles, reviewers: {judge: "Судья", ...roles},
  triggers: {ddd_core: "Затронут DDD Core", security: "Подтверждено замечание по безопасности", contract: "Изменён внешний контракт"},
  checks: {test: "Запуск тестов", lint: "Линтер", mutation: "Мутационные тесты", sast: "SAST", dast: "DAST", complexity: "Метрики сложности", coverage: "Покрытие кода"},
};
const presetNames = {fast: "Лёгкий · Fast Track", standard: "Средний · Standard SDD", deep: "Сложный · Deep Engineering", review: "Только Review"};
const decompositionMode = settings => settings.decomposition_mode ?? (settings.auto_slice ? "auto" : "existing");
const enrichComponents = [
  ["use_glossary", "Глоссарий", 0], ["ocr_agent", "Диагностика", 2], ["briefing", "Брифинг", 3],
  ["use_kb", "Отбор правил", 6], ["code_research", "Исследование кода", 9],
  ["cause_analysis", "Анализ первопричины", 12], ["enrichment", "Сборка контекста", 15],
];
const usesReviewers = gate => ["agent", "hybrid"].includes(gate.mode);
const usesHumanReview = gate => ["human", "hybrid"].includes(gate.mode);
const phaseIndents = {
  architect: {design:0, mermaid:12},
  plan: {engine:0, decomposition_mode:18},
  test_first: {cfg:0, tests:12},
  build: {implementation:0, classification:12},
  verify: {update_map:0, post_code:2, language:3, verify_scope:5, checks:6, incident_replay:11, verify_analysis:12},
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
  if (detail) bar.dataset.detail = detail;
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
  const story = active ? run.story_id + " · " : "";
  const allowance = active ? "Осталось исправлений" : "Лимит исправлений на Story";
  let text = story + "При замечаниях исполнитель Review проверяет заключения и выбирает маршрут. " +
    allowance + " · " + left + (verify.enabled ? " (общий для Verify и Review)." : ".");
  if (review.gate.mode !== "off") {
    const retries = run?.review_retries_left ?? review.gate.max_retries;
    const label = active && run.phase === "review" ? "Осталось повторов" : "Лимит повторов";
    text += "\nОтказ на выходе → " + (retries ? "повтор Review" : "решение человека") +
      ". " + label + " · " + retries + ".";
  }
  return text;
}

// The engine checks the phase output before Plan decomposition and Review's clean-round count.
function timelineSteps(id, config) {
  if (id === "commit") return [positionStep(timelineBar("Коммит"), "commit", 0)];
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
        if (!settings[key] || settings[key]==="off") continue;
        if (key==="cause_analysis") {
          steps.push(positionStep(timelineBar(title,choices.cause_analysis[settings[key]]),key,indent));
          continue;
        }
        const bar = key === "briefing" ?
          timelineBar(title, choices.respondent[settings.respondent] + " · " + choices.depth[settings.depth]) :
          key === "enrichment" ? timelineBar(title, choices.enrichment[settings.enrichment]) :
          timelineBar(title);
        steps.push(positionStep(bar, key, indent));
      }
      break;
    case "architect":
      add("design", "Проектирование");
      if (settings.mermaid) add("mermaid", "Диаграмма Mermaid");
      break;
    case "plan":
      add("engine", timelineBar("План реализации", choices.engine[settings.engine] ?? settings.engine));
      break;
    case "test_first":
      if (settings.cfg) add("cfg", "Карта ветвлений");
      if (settings.cfg && judge) add("scope_graph", timelineBar("Проверка карты ветвлений", "Судья · проверка карты ветвлений"), "cfg");
      add("tests", "Написание тестов");
      break;
    case "build":
      add("implementation", timelineBar("Реализация", settings.browser_tool ? "С доступом к браузеру" : null));
      add("classification", timelineBar("Классификация изменений", "Классификация изменений при наличии правок"));
      break;
    case "verify":
      if (settings.update_map) add("update_map","Обновление карты ветвлений");
      if (settings.post_code && !config.phases.test_first.enabled) add("post_code", "Написание тестов");
      if (settings.checks.length) add("verify_scope","Охват проверок");
      for (const check of settings.checks) {
        add("check:" + check, lists.checks[check], "checks");
      }
      if (settings.incident_replay) add("incident_replay", "Воспроизведение инцидента");
      add("verify_analysis", "Анализ результатов");
      break;
    case "review": {
      for (const role of settings.roles) {
        add("role:" + role, roles[role], "roles");
      }
      if (settings.adversarial && (settings.roles.length || config.phases.build.enabled)) add("adversarial", timelineBar("Арбитр", "Арбитр при наличии заключений"));
      if (!config.phases.build.enabled) {
        add("verdict", timelineBar("Заключение по проекту", "Замечания → отчёт"));
        break;
      }
      for (const [metric, threshold] of Object.entries(settings.thresholds)) {
        if (threshold == null) continue;
        add("threshold:" + metric, timelineBar(labels[metric],
          labels[metric] + " · порог " + threshold), "thresholds");
      }
      add("verdict", "Вердикт ревью");
      break;
    }
    case "approve":
      if (settings.condition === "any_trigger") {
        const triggers = settings.triggers.map(key => lists.triggers[key]);
        add("condition", timelineBar("Условия приёмки", triggers.join(", ") || "Условия не выбраны"));
      }
      break;
  }
  function gateStep(caption, detail) {
    if (id === "approve") return timelineBar(caption, detail);
    const limit = gate.max_retries;
    const retry = limit ? "Отклонено → повтор · лимит " + limit : "Отклонено → решение человека";
    return returnBar(caption, detail + "\n" + retry, limit ? id : null, "gate");
  }
  if (usesReviewers(gate)) {
    const action = id === "approve" ? "Рекомендация" : "Проверка";
    for (const role of gate.reviewers) {
      const name = Object.hasOwn(lists.reviewers, role) ? lists.reviewers[role] : role;
      const routes = id==="build" && role==="judge" ? ["enrich","architect"].filter(p=>config.phases[p].enabled) : [];
      const hint = routes.length ? "\nПри повторном отклонении судья может обосновать возврат в " +
        routes.map(p=>phaseNames[p]).join(" или ") + (gate.mode==="hybrid"?" с подтверждением человека.":".") : "";
      add("reviewer:" + role, gateStep(name, action + " · " + name + hint), "reviewers");
    }
  }
  if (id === "approve") {
    add("human", timelineBar("Решение человека", settings.condition === "always" ? "Решение человека" : "Решение при эскалации"));
  } else if (usesHumanReview(gate)) {
    add("human", gateStep("Решение человека", id === "architect" && gate.mode === "hybrid" && gate.human_condition === "on_findings" ?
      "Решение при замечаниях" : "Решение человека"));
  }
  if (id === "plan") {
    const mode = decompositionMode(settings);
    if (mode === "manual") add("decomposition_mode", timelineBar("Разбиение на Epic и Story", "Утверждение иерархии при необходимости"));
    if (mode === "auto") {
      add("decomposition_mode", timelineBar("Разбиение на Epic и Story", "Предложение Epic и Story при необходимости"));
      if (judge) add("scope_hierarchy", timelineBar("Проверка объёма Story", "Судья · проверка объёма Story"), "decomposition_mode");
      add("decomposition_approval", "Согласование разбиения", "decomposition_mode");
    }
  }
  if (id === "review" && settings.clean_runs_required > 1) {
    const adaptive = settings.adaptive_rounds && config.phases.build.enabled && config.phases.verify.enabled;
    add("clean_runs_required", returnBar("Чистые раунды", "Чистых раундов подряд · " + settings.clean_runs_required + "\n" +
      (adaptive ? "Для небольшой проверенной правки · 1" : "Повтор до набора серии"), id, "clean"));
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
  monitoring = null, factory = null, decorate = null, storiesPanel = null, onChoosing = null, libraryHost = null, completionHost = null, onSelectPhase = null,
  onSelectStory = null, onEditHierarchy = null, toolsHost = null, deliveryHost = null, showZoomReset = true,
  factoryTasks = () => [], factoryView = {}, boardData = () => null, showFactoryMap = !preview}) {
  let draft = workflowDraft(config);
  let currentRun = run, runEvents = [];
  // A task keeps its own admission record even after project Intake changes.
  const admission = monitoring?.admission ?? (!monitoring && (task?.factory_version!=null || run?.factory)
    ? task?.factory_intake ?? {} : null);
  if (admission) monitoring={phase_enabled:true,admission};
  const hasRoute = () => (factory || currentRun?.factory) &&
    ["architect","plan","test_first","build","verify","review"].some(key=>draft.phases[key]?.enabled);
  const routeHint = "Исполнитель обосновывает маршрут. Судья оценивает достаточность фактов и объясняет, какие пробелы влияют на решение.";
  let returned = null, links = [], returnHistory = [];
  const repeated = new Set();
  const internalReturns = new Set();
  let activeInternalReturn = null;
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
  const projectPath = "/projects/" + idPath(projectId ?? task?.project_id);
  const projectMap = !taskId && projectId && !run && !preview;
  const path = projectMap ? projectPath + "/workflow" : "/tasks/" + idPath(taskId) + "/config";
  const promptPath=task?.factory_version ? "/tasks/"+idPath(taskId)+"/pinned-prompts" : projectPath+"/prompts";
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
  // Only the first card sets the next column's start. All other cards
  // size independently, even when a neighbouring caption wraps.
  function positionLanes() {
    if (getComputedStyle(route).display !== "grid") return;
    const columns = [...route.querySelectorAll(".lane-content")];
    const heights = columns.map(column =>
      column.querySelector(".workflow-steps > li")?.getBoundingClientRect().height / zoom || 38);
    let offset = 0;
    columns.forEach((column, i) => {
      column.style.setProperty("--lane-offset",offset+"px");
      offset += heights[i] + 6;
    });
  }
  const layoutObserver = new ResizeObserver(queueLinks);
  const storyFlow = deliveryHost || el("div", null, "fanout-info");
  const diagram = el("section", null, "workflow-diagram");
  diagram.setAttribute("aria-label", "Схема воркфлоу");
  const timelineViewport = el("div", null, "timeline-viewport");
  const canvas = el("div", null, "workflow-canvas");
  const route = el("ol", null, "workflow-route");
  const phaseHelp = mountPhaseHelp(canvas);
  route.setAttribute("aria-label", "Порядок выполнения");
  const returns = svg("svg");
  returns.classList.add("workflow-returns");
  returns.setAttribute("aria-label", "Возвраты между фазами");
  returns.setAttribute("preserveAspectRatio", "none");
  function updateReturnLinks() {
    linkFrame = 0;
    positionLanes();
    const box = returns.getBoundingClientRect();
    if (!box.width || !box.height) return;
    returns.setAttribute("viewBox", [0, 0, box.width, box.height].join(" "));
    const paths = [];
    for (const source of route.querySelectorAll("[data-return-to]")) {
      const target = route.querySelector('[data-lane="' + source.dataset.returnTo + '"] .workflow-steps > li:not([data-active=false])');
      if (!target) continue;
      const from = source.getBoundingClientRect(), to = target.getBoundingClientRect();
      const kind = source.dataset.returnKind;
      const targetLeft = target.closest(".lane-content").getBoundingClientRect().left - box.left;
      const startX = from.left - box.left;
      const startY = from.top + from.height / 2 - box.top;
      const endX = to.left - box.left;
      const endY = to.top + to.height / 2 - box.top + (kind === "clean" ? 4 * zoom : 0);
      const path = svg("path");
      const offset = kind === "gate" ? 4 : -3;
      const rail = targetLeft + offset * zoom;
      const d = "M "+startX+" "+startY;
      path.setAttribute("d", d+" H "+rail+" V "+endY+" H "+endX);
      path.setAttribute("stroke-dashoffset",-(startX+startY)%8);
      path.setAttribute("marker-end", "url(#" + returnArrowId + ")");
      path.dataset.kind = kind;
      const key = source.dataset.returnTo + "/" + source.dataset.step;
      path.dataset.state = !currentRun ? "possible" : key === activeInternalReturn ? "active" : "past";
      paths.push(path);
    }
    const obstacles=[...route.querySelectorAll(".lane-content [data-step], .lane-markers")].map(node=>node.getBoundingClientRect());
    const ink=svg("g"), arrows=[];
    for (const link of links) {
      const {path,group}=drawReturn(link,box,zoom,returnArrowId,obstacles);
      ink.append(path);
      arrows.push(group);
    }
    // Keep counters above every line. Preserve hover, focus and animation
    // across polls when neither the geometry nor the history changed.
    const layers=[returnDefs,...paths,ink,...arrows];
    if (layers.length===returns.childElementCount && layers.every((node,i)=>node.isEqualNode(returns.children[i]))) return;
    const focused=returns.contains(document.activeElement) && document.activeElement.dataset;
    returns.replaceChildren(...layers);
    if (focused) arrows.find(node=>node.dataset.from===focused.from && node.dataset.to===focused.to)?.focus({preventScroll:true});
  }
  route.addEventListener("toggle", queueLinks, true);
  const emptyRoute = el("p", "Нет участвующих фаз", "graph-note");
  const omitted = el("p", null, "workflow-omitted graph-note");
  canvas.append(route, returns, emptyRoute);
  timelineViewport.append(canvas);
  const transition = mountTransitionContext({api,taskId,hasRoute,projectPath:projectMap ? projectPath : null,demo,runs,onSelectStory,draft:()=>draft,
    modelWindow:id=>(Array.isArray(modelData) ? modelData : modelData?.models || []).find(m=>m.id===id)?.context_window,
    onChange:()=>markChanged(true,true), onClose:()=>setContextOpen(false),
    pending:()=>Array.from(pendingPrompts.values())});
  const context = transition.panel;
  const modal = el("dialog", null, "phase-dialog editing-phase");
  const form = el("div", null, "phase-form");
  const scroll = el("div", null, "phase-dialog-scroll");
  const heading = el("header", null, "phase-dialog-heading");
  const body = el("div", null, "phase-dialog-body");
  const side = el("div", null, "phase-side");
  const modalError = el("div",null,"timeline-save-error");
  modalError.setAttribute("role","alert");
  const closeEditor = button("",()=>closePhaseEditor());
  closeEditor.className = "phase-close";
  closeEditor.append(icon("x"));
  const contextToggle = button("",()=>setContextOpen(context.hidden));
  contextToggle.className = "phase-context-toggle";
  contextToggle.title = "Контекст перехода";
  contextToggle.setAttribute("aria-label","Контекст перехода");
  contextToggle.append(icon("panel-right"),el("span","Контекст перехода"));
  const modalHelp = mountPhaseHelp(modal);
  let inspectContext, sourceStep, closing = false, editorScrollTop = 0;
  function setContextOpen(open) {
    if (open) {
      editorScrollTop = scroll.scrollTop;
      side.append(context);
      transition.open(editingPhase, currentRun, sourceStep);
    } else transition.close();
    side.hidden = !open;
    modal.classList.toggle("with-context",open);
    contextToggle.setAttribute("aria-expanded",String(open));
    if (modal.open) {
      contextToggle.focus({preventScroll:true});
      if (modal.clientWidth < 850) {
        if (open) side.scrollIntoView({block:"start"});
        else scroll.scrollTop = editorScrollTop;
      }
    }
  }
  const track = el("div", null, "workflow-track");
  track.append(timelineViewport);
  diagram.append(track, omitted);
  // The horizontal scroller is the sticky containing block, but vertical scrolling belongs to the page.
  function pinPhaseHeaders() {
    const bounds = timelineViewport.getBoundingClientRect();
    const offset = Math.max(0, Math.min(bounds.height, -bounds.top));
    timelineViewport.style.setProperty("--lane-top", offset / zoom + "px");
  }
  const positionContext = () => {
    pinPhaseHeaders();
    if (!currentRun || modal.open) return;
    if (context.hidden) context.remove();
    else if (context.parentElement !== track) track.append(context);
  };
  const contextObserver = new ResizeObserver(positionContext);
  contextObserver.observe(map);
  window.addEventListener("scroll", pinPhaseHeaders, {passive:true});
  const phaseCount = el("span", null, "graph-note");
  const mapTools = el("div", null, "graph-map-tools");
  let zoom = 1;
  const resetZoom = button("100%", () => scaleMap(1));
  const factoryHost = el("div", null, "factory-viewport");
  factoryHost.hidden = true;
  const scope = (demo ? "demo:" : "local:") + (projectId ?? task?.project_id ?? taskId);
  let factoryMap = null, factoryLanes = [];
  if (showFactoryMap) {
    factoryHost.setAttribute("role","region");
    factoryHost.setAttribute("aria-label","Фабрика");
    diagram.prepend(factoryHost);
  }
  function syncFactoryView() {
    if (!showFactoryMap) return;
    factoryHost.hidden = !factoryLanes.length;
    if (factoryHost.hidden) return;
    factoryMap ??= mountFactoryMap(factoryHost, scope, id => id === "monitoring" ? openMonitoring() : selectPhase(id),
      factoryView, {preview});
    const tasks = factoryTasks();
    factoryMap.update(factoryStations(factoryLanes, draft, currentRun, tasks), {
      board:boardData(), tasks, run:currentRun, events:runEvents, returns:returnHistory, demo
    });
  }
  resetZoom.dataset.unscaled="";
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
    resetZoom.toggleAttribute("data-unscaled",next===1);
    queueLinks();
  }
  timelineViewport.addEventListener("wheel", event => {
    if (!(event.ctrlKey || event.metaKey) || !event.deltaY) return;
    event.preventDefault();
    const rect = timelineViewport.getBoundingClientRect();
    const next = Math.max(.6, Math.min(1.8, Math.round((zoom - Math.sign(event.deltaY) * .1) * 10) / 10));
    scaleMap(next, event.clientX - rect.left, event.clientY - rect.top);
  }, {passive:false});
  if (!toolsHost) mapTools.append(phaseCount);
  if (showZoomReset) mapTools.append(resetZoom);
  if (run) {
    inspectContext = button("Контекст перехода", () => {
      if (context.hidden) transition.open(selected,currentRun);
      else transition.close();
      positionContext();
      if (!context.hidden && context.getBoundingClientRect().top >= innerHeight)
        context.scrollIntoView({block:"start"});
      inspectContext.setAttribute("aria-expanded",String(!context.hidden));
    });
    inspectContext.setAttribute("aria-expanded","false");
    if (toolsHost) {
      inspectContext.title=inspectContext.textContent;
      inspectContext.setAttribute("aria-label",inspectContext.title);
      inspectContext.replaceChildren(icon("panel-right"));
    }
    mapTools.append(inspectContext);
  }
  if (toolsHost) {
    map.append(el("h3","Карта фаз","sr-only"));
    toolsHost.prepend(mapTools);
  }
  else {
    const mapHeading = el("div", null, "graph-heading");
    mapHeading.append(el("h3", "Карта фаз"), mapTools);
    map.append(mapHeading);
  }
  map.append(diagram);
  if (!deliveryHost) map.append(storyFlow);
  layout.append(map);
  if (storiesPanel) layout.append(storiesPanel);
  if (preview && !toolsHost) {
    const presetTitle = presetNames[draft.preset_name]?.split(" · ").at(-1) ?? draft.preset_name;
    toolbar.append(el("h2", "Предпросмотр · " + presetTitle));
    editor.append(toolbar);
  } else if (!preview) {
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
        const bundle=projectMap && !demo && prompts.length
          ? await api(path,{config:submitted,prompts:prompts.map(([,record])=>record)}) : null;
        for (const [index,[key, record]] of prompts.entries()) {
          const saved = bundle ? bundle.records[index] : await api(projectPath + "/prompts", record);
          snapshotPrompts[record.phase] ??= {};
          snapshotPrompts[record.phase][record.role] = saved;
          if (pendingPrompts.get(key) === record) pendingPrompts.delete(key);
          syncPrompts(record.phase);
        }
        const saved = bundle ? bundle.config : await api(path, {config: submitted});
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
    if (open) return openPhaseEditor(id);
    selected = id;
    if (currentRun && !context.hidden) transition.open(selected,currentRun);
    onSelectPhase?.(id);
    for (const node of diagram.querySelectorAll("[data-phase]")) {
      node.dataset.selected = String(node.dataset.phase === selected);
    }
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
  function renderEditor() {
    const id = editingPhase;
    const commit = id === "commit";
    const intake = id==="monitoring";
    const title = intake ? "Intake" : commit ? "Commit" : PHASES.find(([key])=>key===id)[1];
    const enabled = intake || (commit ? draft.completion.auto_commit : isEnabled(draft.phases,id));
    const caption = el("h2", title);
    if (!commit) caption.prepend(icon(intake ? "activity" : phaseIcons[id]));
    form.dataset.lane = id;
    form.dataset.editing = "";
    form.dataset.active = String(enabled);
    form.toggleAttribute("data-project-review",id==="review" && !draft.phases.build.enabled);
    modal.setAttribute("aria-label",(readOnly || intake ? "Просмотр " : "Настройки ") + title);
    closeEditor.title = (readOnly || intake ? "Закрыть настройки " : "Сохранить и закрыть настройки ") + title;
    closeEditor.setAttribute("aria-label",closeEditor.title);
    heading.replaceChildren(caption);
    body.replaceChildren();
    if (intake) {
      const facts=[task?.number ? "Задача №"+task.number : "Приём задачи", admission.revision && "Intake v"+admission.revision,
        admission.started && new Date(admission.started*1000).toLocaleString("ru-RU")];
      body.append(el("p",facts.filter(Boolean).join(" · "),"graph-note"));
      for(const row of admissionSteps()) {
        const item=el("section",null,"timeline-editor");
        item.dataset.step=row.dataset.step;
        item.append(el("strong",row.textContent),el("p",row.dataset.detail,"graph-note"));
        body.append(item);
      }
    } else if (commit) {
      const fields = el("fieldset",null,"timeline-editor");
      fields.disabled = readOnly;
      checkboxField(fields,"Итоговый коммит",enabled,checked=>{
        draft.completion.auto_commit = checked;
        markChanged(true,true);
      });
      fields.append(el("p","Сохранить изменения всех Story одним коммитом после успешного завершения задачи.","graph-note"));
      body.append(fields);
    } else phaseEditor(form, heading, id, title, enabled);
    heading.append(closeEditor);
    body.append(side);
    const key = sourceStep?.startsWith("threshold:") ? "thresholds" : sourceStep;
    const target = key && body.querySelector('[data-step="' + CSS.escape(key) + '"]');
    if (target) target.dataset.target = "";
    modalHelp.refresh();
    return target;
  }
  function openPhaseEditor(id, step = null) {
    if (id === "monitoring" && !admission) return openMonitoring(step);
    if (modal.open || !valid()) return;
    transition.close();
    inspectContext?.setAttribute("aria-expanded","false");
    if (id !== "commit" && id !== "monitoring") selectPhase(id,false);
    editingPhase = id;
    sourceStep = step;
    modalError.textContent = "";
    setContextOpen(false);
    scroll.replaceChildren(heading,modalError,body);
    form.replaceChildren(scroll);
    if (!preview && id !== "commit" && id !== "monitoring") form.prepend(contextToggle);
    modal.append(form);
    diagram.append(modal);
    const target = renderEditor();
    modal.showModal();
    scroll.scrollTop = 0;
    closeEditor.focus({preventScroll:true});
    if (target) {
      const settings = target.querySelector("details:not([hidden])");
      if (settings) settings.open = true;
      target.scrollIntoView({block:"nearest"});
    }
  }
  async function closePhaseEditor() {
    if (!modal.open || closing || !valid()) return false;
    closing = true;
    try {
      if (!readOnly) await flush();
      if (!modal.open || !valid()) return false;
      const id = editingPhase;
      transition.close();
      modal.close();
      modal.remove();
      modal.replaceChildren();
      modalHelp.refresh();
      editingPhase = null;
      drawMap();
      const lane = route.querySelector('[data-lane="'+id+'"]');
      const target = sourceStep && lane?.querySelector('[data-step="'+CSS.escape(sourceStep)+'"]');
      (target || diagram.querySelector('[data-phase="'+id+'"] .phase-title') || timelineViewport).focus({preventScroll:true});
      const query = new URLSearchParams(location.hash.slice(1));
      if (query.get("focus")==="phase") {
        query.delete("focus");
        history.replaceState(history.state,"","#"+query);
      }
      return true;
    } catch (e) {
      modalError.textContent = e.message;
      scroll.scrollTop = 0;
      return false;
    } finally { closing = false; }
  }
  modal.addEventListener("cancel", event=>{
    event.preventDefault();
    closePhaseEditor();
  });
  modal.addEventListener("click", event=>{
    if (event.target!==modal) return;
    const rect=modal.getBoundingClientRect();
    if (event.clientX<rect.left || event.clientX>rect.right || event.clientY<rect.top || event.clientY>rect.bottom) closePhaseEditor();
  });
  route.addEventListener("click", event=>{
    const bar=event.target.closest(".lane-content [data-step]");
    if (bar) openPhaseEditor(bar.closest("[data-lane]").dataset.lane,bar.dataset.step);
  });
  function phaseEditor(lane, heading, id, title, enabled) {
    const projectReview = lane.hasAttribute("data-project-review");
    const phase = draft.phases[id], {settings, gate} = phase;
    const editorSteps = el(readOnly ? "fieldset" : "div",null,"timeline-editor");
    if (readOnly) {
      editorSteps.disabled = true;
      editorSteps.setAttribute("aria-label", "Настройки " + title);
    }
    body.append(editorSteps);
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
      for (const bar of lane.querySelectorAll(".workflow-steps > li")) {
        const key = bar.dataset.step;
        if (key === "scope_graph") bar.dataset.active = String(enabled && settings.cfg);
        if (key === "thresholds") bar.dataset.active = String(enabled && Object.values(settings.thresholds).some(value => value != null));
        if (key === "clean_runs_required") bar.dataset.active = String(enabled && settings.clean_runs_required > 1);
      }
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
        const top = scroll.scrollTop;
        renderEditor();
        scroll.scrollTop = top;
      } else refreshSteps();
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
    heading.append(toggle);

    const execution = el("div", null, "timeline-general");
    if (id === "review" || id === "approve") {
      const note = id === "approve" ? "Решение принимает человек. Промпты для рекомендаций доступны в проверке результата." :
        projectReview ? "Проверка текущих файлов проекта без изменения кода. Промпт и модель выбираются для каждого ревьюера." :
        "У каждого ревьюера свои настройки. Модель для разбора замечаний выбирается в разделе «Вердикт ревью».";
      execution.append(el("p", note, "graph-note"));
    } else {
      executorModel(execution,id,update,true);
      if (id === "enrich") {
        const mode = {session:phase.model_options?.executor?.session ?? "fresh"};
        inputFor(execution,mode,"session","Сессии Enrich",
          {choices:{continue:"Совместная",fresh:"Раздельные"}},ok=>{
            ((phase.model_options ??= {}).executor ??= {}).session = mode.session;
            update(ok,true);
          });
        execution.append(el("small",mode.session==="continue"
          ? "Сбор OCR, брифинг и исследование используют модель Enrich и общую историю. Участники консилиума и ревьюеры работают отдельно."
          : "Каждый этап начинает новую сессию. Результаты передаются через сводку и материалы фазы.","graph-note"));
      }
      const executor = disclosure(execution, "executor", "Промпт");
      executor.previousElementSibling.dataset.help = "Определяет работу агента на этой фазе. Общие правила проекта загружаются отдельно из AGENTS.md.";
      promptField(executor, id, "executor");
    }
    if (dependants.has(id) && !draft.phases.build.enabled) {
      execution.append(el("p", "Фаза выполняется при включённом Build.", "graph-note"));
    }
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
      if(key==="use_kb" && !readOnly) {
        const kb=button("Правила",()=>openKnowledge({host:modal,api,base:projectPath,demo,
          refresh:()=>transition.refresh()}));
        kb.className="kb-open";
        kb.setAttribute("aria-label","Открыть базу знаний проекта");
        kb.prepend(icon("bookmark"));
        bar.append(kb);
      }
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
          if (key === "ocr_agent") {
            const bar = add(key, null, Boolean(settings[key]), key, indent);
            const toggle = {[key]:Boolean(settings[key])};
            inputFor(bar, toggle, key, title, {}, ok => {
              settings[key] = toggle[key];
              settings.ocr_prompt ??= "Сопоставь текст документа, поля модели, валидацию и итог. Найди первую доказанную ошибку. При каждом разборе OCR проверь по недавним обработкам гипотезу о серийном сбое, даже если повтор успешен или уже найден другой дефект.";
              settings.ocr_model ??= null;
              if (settings[key]) openPhaseSettings.add(id + "/" + key);
              update(ok, true);
            });
            if (settings[key]) {
              const body = disclosure(bar, key, "Агент диагностики");
              body.append(el("small","Агент и судья проверяют недавние ошибки и успешные обработки на признаки серии. При доступной истории обращения видны в Logs."));
              if (phase.model_options?.executor?.session === "continue") {
                body.append(el("small","Используется модель Enrich. В исследовании кода доступны те же инструменты OCR и общий лимит запросов."));
              } else inputFor(body, settings, "ocr_model", "Модель агента диагностики", {choices:{...activeCatalog,"":"Как в Enrich"},nullable:true}, update);
              const prompt=inputFor(body, settings, "ocr_prompt", "Задание агенту диагностики", {long:true}, update);
              prompt.required=true;
              prompt.rows=6;
            }
          } else if (key === "cause_analysis") {
            const value = {cause_analysis:settings.cause_analysis ?? "off"};
            const bar = add(key, null, value.cause_analysis!=="off", key, indent);
            inputFor(bar, value, key, title, {choices:choices.cause_analysis}, ok => {
              settings.cause_analysis=value.cause_analysis;
              if (value.cause_analysis!=="off") settings.code_research=true;
              update(ok, true);
            });
          } else if (key === "code_research" && settings.cause_analysis && settings.cause_analysis!=="off") {
            const bar = add(key, null, true, key, indent);
            bar.append(el("small","Исследование кода включено для анализа первопричины"));
          } else if (key === "enrichment") {
            const bar = add(key, null, true, key, indent);
            inputFor(disclosure(bar, key, title), settings, key, "Режим сборки контекста", {choices:choices.enrichment}, update);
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
      case "architect": {
        const design = disclosure(add("design", null), "design", "Проектирование");
        inputFor(design, settings, "use_kb", "Уточнять правила по запросу", {}, update);
        design.append(el("small","Архитектор и его ревьюеры получают контекст Enrich. При необходимости они могут сами запросить недостающие правила."));
        optional("mermaid", "Диаграмма Mermaid");
        break;
      }
      case "plan":
        settingsStep("engine", "План реализации");
        break;
      case "test_first":
        optional("cfg", "Карта ветвлений");
        if (usesReviewers(gate) && gate.reviewers.includes("judge")) add("scope_graph", "Судья · проверка карты ветвлений", settings.cfg, "cfg");
        add("tests", "Написание тестов");
        break;
      case "build":
        settingsStep("implementation", "Реализация", ["browser_tool", "max_corrections"]);
        add("classification", "Классификация изменений");
        break;
      case "verify": {
        optional("update_map", "Обновление карты ветвлений");
        optional("post_code", "Написание тестов после реализации", undefined, !draft.phases.test_first.enabled);
        settingsStep("language", "Команды проверки", ["language","directory"]);
        if (settings.checks.length) add("verify_scope","Охват проверок");
        const checks = settingOrder("checks", lists.checks);
        for (const check of checks) {
          const bar = add("check:" + check, null, settings.checks.includes(check), "checks");
          settingCheckbox(bar, "checks", check, lists.checks[check], checks);
        }
        const replay = add("incident_replay", null, !!settings.incident_replay);
        const toggle = {incident_replay: !!settings.incident_replay};
        inputFor(replay, toggle, "incident_replay", "Воспроизведение инцидента", {}, ok => {
          settings.incident_replay = toggle.incident_replay;
          replay.dataset.active = String(enabled && settings.incident_replay);
          update(ok);
        });
        add("verify_analysis", "Анализ результатов");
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
        if (projectReview) add("verdict","Заключение по проекту");
        else {
          const verdict=disclosure(add("verdict",null),"verdict","Вердикт ревью");
          executorModel(verdict,id,update);
          promptField(verdict,id,"executor");
        }
        break;
      }
      case "approve":
        settingsStep("condition", "Условия приёмки",
          settings.condition === "any_trigger" ? ["condition", "triggers"] : ["condition"]);
        break;
    }

    startStage("gate", id === "approve" ? "Рекомендации агентов" : "Проверка результата");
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
      const body = disclosure(add("decomposition_mode", null, mode !== "existing"), "decomposition_mode", "Разбиение на Epic и Story");
      renderDecomposition(body, settings, update);
      if (usesReviewers(gate) && gate.reviewers.includes("judge")) add("scope_hierarchy", "Судья · проверка объёма Story", mode === "auto", "decomposition_mode");
      add("decomposition_approval", "Согласование разбиения", mode === "auto", "decomposition_mode");
    }
    if (id === "review") {
      startStage("finish", "Завершение ревью");
      const body = settingsStep("clean_runs_required", "Чистые раунды");
      if (draft.phases.build.enabled && draft.phases.verify.enabled && "adaptive_rounds" in settings) {
        renderSetting(body, id, "adaptive_rounds", update);
        body.append(el("small","Для одной Story без сигналов риска, если все проверяющие явно сочли один раунд достаточным. Все выбранные роли сохраняются.", "graph-note"));
      }
    }
    if (id==="enrich" && hasRoute()) {
      startStage("finish", "Решение фабрики");
      const body=disclosure(add("route",null,true,"human"),"route","Выбор маршрута");
      const baseMode=monitoring?.automation ?? currentRun?.factory?.automation;
      const guidance={
        inherit:usesHumanReview(gate) ? "В Enrich включено ручное согласование. Маршрут выбираете вы." : ({manual:"В Intake выбран ручной режим. Маршрут выбираете вы.",
          guarded:"В Intake выбран авторазбор. Composer закрывает подтверждённые штатные случаи, остальные решения за вами.",
          auto:"В Intake выбран автоматический режим. Composer применяет проверенный маршрут."})[baseMode] ||
          "Используется режим согласований фабрики из Intake.",
        human:"Вы выбираете следующий шаг после заключения судьи.",
        agent:"Судья решает, принять ли маршрут, запросить уточнение существенного пробела или передать выбор вам.",
        auto:"Composer применяет проверенный маршрут без возражений судьи. Возможен один дополнительный раунд Enrich."
      };
      const mode=el("small",null,"graph-note");
      const choice=inputFor(body,settings,"route_decider","Кто выбирает маршрут",
        {choices:{inherit:"Как в Intake",human:"Человек",agent:"Агент",auto:"Автоматически"}},update);
      choice.value=settings.route_decider || "inherit";
      const describe=()=>{mode.textContent=guidance[choice.value];};
      describe();
      choice.addEventListener("change",describe);
      body.append(mode,el("p",routeHint,"graph-note"),
        el("p","При споре решение остаётся за человеком. Режим действует для новых задач и не меняет согласование других этапов.","graph-note"));
    }
    refreshSteps();
  }
  function phaseHeading(id, title, skipped = false) {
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
    heading.dataset.selected = String(!decorate && selected === id);
    const inspect = button(title, () => selectPhase(id));
    inspect.setAttribute("aria-haspopup","dialog");
    inspect.className = "phase-title";
    if (!skipped) inspect.prepend(icon(phaseIcons[id]));
    inspect.setAttribute("aria-label", "Открыть настройки " + title);
    heading.append(inspect);
    if (blocked && skipped) heading.append(el("small", "Пропуск · Build выключен"));
    if (currentRun && enabled) {
      const status = {running:"Выполняется", waiting:"Ожидает решения"};
      if (progress) {
        const {count,total} = progress;
        const track = el("span", null, "phase-meter");
        track.setAttribute("role","progressbar");
        track.setAttribute("aria-label", title + " · Пройдено Story");
        track.setAttribute("aria-valuemin","0");
        track.setAttribute("aria-valuemax",String(total));
        track.setAttribute("aria-valuenow",String(count));
        track.setAttribute("aria-valuetext",count + " из " + total + " Story");
        heading.style.setProperty("--story-progress", (100 * count / total) + "%");
        heading.dataset.storyCount = String(count);
        heading.append(track, el("small",count+"/"+total,"phase-count"));
      } else if (complete && !current) {
        const check=el("span",null,"phase-check");
        check.title="Фаза пройдена";
        check.setAttribute("role","img");
        check.setAttribute("aria-label",check.title);
        check.append(icon("check"));
        heading.append(check);
      }
      if (status[state] && (current || !progress)) {
        const paused = state === "waiting" && currentRun.decision?.kind === "manual_pause";
        const rework = state === "running" && progress?.repeated;
        const indicator = el("small", paused ? "На паузе" : rework ? "Повтор · "+currentRun.story_id : status[state], "phase-status");
        if (paused) indicator.dataset.paused = "";
        if (rework) indicator.dataset.rework = "";
        heading.append(indicator);
      }
      if (returned?.from[0] === id) {
        const back=el("span","↩","graph-actual-return");
        back.title=[returned.from[1]+" → "+returned.to[1],returned.story].filter(Boolean).join(" · ");
        back.setAttribute("aria-label","Возврат · "+back.title);
        back.setAttribute("role","img");
        heading.append(back);
      }
    }
    return heading;
  }
  // Project channels remain live. A single task shows only its own receipt.
  function admissionSteps() {
    const rows=[];
    if(admission.source==="notifications") {
      rows.push(["notifications","Уведомления","Фабрика получила уведомление."],
        ["rules","Правила отбора","Уведомление прошло отбор для создания задачи."]);
    } else if(admission.source==="schedule") {
      rows.push(["schedule","Мониторинг","Задача поступила по результатам проверки источника."]);
    }
    const origin={followup:"Задача создана по сопутствующему дефекту.",replay:"Задача создана для повторной проверки."};
    rows.push(["formation","Формирование задачи",origin[admission.source] || "Фабрика сформировала задание для Enrich."]);
    if(currentRun) rows.push(["intake_action","Запуск задачи","Задача передана в работу."]);
    return rows.map(([key,label,detail],index)=>{
      const bar=positionStep(timelineBar(label,detail),key,index*5);
      bar.dataset.progress="passed";
      bar.setAttribute("aria-description","Этап пройден");
      return bar;
    });
  }
  async function openMonitoring(step) {
    if(admission) return openPhaseEditor("monitoring",step);
    try {
      await factory?.(step);
    } catch (e) { error.textContent=e.message; }
  }
  function monitorTitle(omitted=false) {
    const node=el(omitted ? "span" : "h4",null,omitted ? "intake-off" : "graph-node");
    node.dataset.phase="monitoring";
    node.dataset.state=omitted ? "off" : "on";
    const open=button("Intake",()=>openMonitoring());
    open.className=omitted ? "intake-add" : "phase-title";
    open.title=admission ? "Как задача поступила в работу" : omitted ? "Настроить первую фазу проекта" : "Настроить условия запуска задач в проекте";
    open.setAttribute("aria-haspopup","dialog");
    if (projectMap) open.setAttribute("aria-label","Открыть настройки Intake");
    open.prepend(icon("activity"));
    node.append(open);
    if(admission) node.dataset.progress="passed";
    if(!omitted && monitoring.status) {
      node.dataset.intake=monitoring.status;
      const status=el("span",({closed:"✓",filled:"✓",paused:"Ⅱ",error:"!",full:"Ⅱ"})[monitoring.status] || "","intake-lamp");
      status.title=monitoring.error || ({open:"Приём открыт",working:"Обработка",closed:"Приём завершён",idle:"Ожидает запуска",paused:"Пауза",filled:"Пакет заполнен",full:"Очередь заполнена"})[monitoring.status] || "";
      node.append(status);
    }
    return node;
  }
  function monitorSteps() {
    if(admission) return admissionSteps();
    const {notifications,interval,source,intake,queue_paused,active_steps=[]}=monitoring;
    const visible=enabledIntakeSteps(monitoring);
    const help={
      watch_fixes:"Наблюдение по планам Journal без запуска новых задач",
      notifications:intake==="single" ? "Ожидать уведомления до первой новой задачи" : "Принимать входящие сообщения",
      schedule:"Каждые "+interval+" мин · "+
        (source==="ocr" ? "Проверка новых обработок OCR на сервере" : "Проверка файлов проекта"),
      rules:"Настроить отбор уведомлений по фразам и действие при совпадении",
      formation:notifications ? "Настроить название и задание для Enrich. Проверить результат на примере." :
        "Посмотреть, как из находки агента формируется задача",
      intake_action:queue_paused ? "Очередь на паузе" : "Запускать задачи по очереди. Одновременно в работе до "+(monitoring.parallel || 1),
    };
    return Object.entries(INTAKE_STEPS).filter(([key])=>visible[key]).map(([key,label],index)=>{
      const bar=positionStep(timelineBar(label,help[key]),key,index*5);
      if(active_steps.includes(key)) bar.dataset.runState="running";
      else if(monitoring.status) bar.dataset.intake=monitoring.status;
      return bar;
    });
  }
  function drawDiagram(enabledPhases) {
    layoutObserver.disconnect();
    layoutObserver.observe(canvas);
    const focused = route.contains(document.activeElement) && document.activeElement.closest(".run-marker,.queue-toggle");
    const lanes = [...enabledPhases];
    factoryLanes = [];
    if (monitoring?.phase_enabled) lanes.unshift(["monitoring","Intake"]);
    if (draft.phases.build.enabled && draft.completion.auto_commit) lanes.push(["commit", "Commit"]);
    canvas.style.setProperty("--lane-count", Math.max(1, lanes.length));
    route.style.setProperty("--lane-columns", "repeat(" + Math.max(1,lanes.length) + ",minmax(0,1fr))");
    route.replaceChildren(...lanes.map(([id, title], index) => {
      const lane = el("li", null, "workflow-lane");
      lane.dataset.lane = id;
      if (id === "review" && !draft.phases.build.enabled) lane.dataset.projectReview = "";
      lane.style.setProperty("--column", index + 1);
      const heading = id === "monitoring" ? monitorTitle() : id === "commit" ? el("h4", title) : phaseHeading(id, title);
      lane.append(heading);
      if (id === "review") {
        const trigger = draft.phases.review.settings.trigger;
        if (trigger === "manual" || (trigger === "pre_commit" && draft.phases.build.enabled)) {
          heading.append(el("small", choices.trigger[trigger]));
        }
      }
      const steps = el("ol", null, "workflow-steps");
      steps.setAttribute("aria-label", "Этапы " + title);
      const visibleSteps = id === "monitoring" ? monitorSteps() : timelineSteps(id, draft);
      if (currentRun) {
        for (const step of visibleSteps) {
          if (!step.dataset.returnTo || internalReturns.has(id+"/"+step.dataset.step)) continue;
          delete step.dataset.returnTo;
          delete step.dataset.returnKind;
        }
      }
      if (id==="enrich" && hasRoute()) visibleSteps.push(positionStep(timelineBar("Выбор маршрута",routeHint),"route",19));
      // Share the enabled steps before the timeline adds markers and task-specific links.
      if (showFactoryMap) factoryLanes.push({id, title, steps:visibleSteps.map(step=>({
        key:step.dataset.step, label:step.textContent, detail:step.dataset.detail,
        running:step.dataset.runState==="running"
      }))});
      steps.style.setProperty("--step-intervals", Math.max(0, visibleSteps.length - 1));
      visibleSteps.forEach((step, index) => step.style.setProperty("--step-index", index));
      steps.append(...visibleSteps);
      const content = el("div", null, "lane-content");
      content.append(steps);
      layoutObserver.observe(content);
      if (steps.firstElementChild) layoutObserver.observe(steps.firstElementChild);
      lane.append(content);
      return lane;
    }));
    if (decorate) decorate(route);
    syncFactoryView();
    links=returnLinks(route,draft.phases,currentRun ? returnHistory : null);
    if (currentRun) drawRunMarkers(route,currentRun,runEvents,expandedQueues,queueLinks);
    phaseHelp.refresh();
    if (focused) {
      const match = [...route.querySelectorAll(".run-marker,.queue-toggle")].find(node =>
        node.dataset.id === focused.dataset.id && node.dataset.kind === focused.dataset.kind &&
        node.dataset.forStory === focused.dataset.forStory && node.dataset.queue === focused.dataset.queue);
      match?.focus({preventScroll:true});
    }
    route.hidden = !lanes.length;
    emptyRoute.hidden = Boolean(lanes.length);
    const skipped = PHASES.filter(phase => !lanes.includes(phase));
    const offerMonitoring = factory && !monitoring?.phase_enabled;
    omitted.hidden = !skipped.length && !offerMonitoring;
    omitted.replaceChildren(el("span", "Вне маршрута"),
      ...(offerMonitoring ? [monitorTitle(true)] : []),
      ...skipped.map(([id, title]) => phaseHeading(id, title, true)));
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
    // Non-structural edits change gate and retry hints without replacing the focused field.
    for (const [id,,name] of PHASES) {
      const heading=diagram.querySelector('[data-phase="'+id+'"]');
      const inspect=heading?.querySelector(".phase-title");
      if (!inspect) continue;
      const phase=draft.phases[id];
      const back=heading.querySelector(".graph-actual-return");
      inspect.title=[
        [name,phase.model || "Модель окружения",(id==="approve" ? APPROVE_GATES : GATES)[phase.gate.mode]].join(" · "),
        id==="review" && phase.enabled && reviewGuidance(draft,currentRun),
        repeated.has(id) && "Повтор фазы в этом запуске",
        back && "Возврат · "+back.title,
      ].filter(Boolean).join("\n");
    }
    phaseCount.textContent = "Включено фаз · " + (enabledPhases.length + Number(!!monitoring?.phase_enabled)) +
      " / " + (PHASES.length + Number(!!factory || !!monitoring?.phase_enabled));
  }
  function focusPhase(id) {
    diagram.querySelector('[data-phase="' + id + '"] .phase-title')?.focus();
  }
  async function handleMapKey(event) {
    if (factoryHost.contains(event.target)) return;
    if (modal.contains(event.target) && !["j","k","g","arrowup","arrowdown"].includes(event.key.toLowerCase())) return;
    if (previewGraph || context.contains(event.target) || event.target.closest(".phase-side")) return;
    if (event.altKey || event.ctrlKey || event.metaKey ||
        event.target.closest("input:not([type=checkbox]),textarea,select,[contenteditable=true]")) return;
    if (event.target.matches(".lane-content [data-step]") && ["Enter"," "].includes(event.key)) {
      event.preventDefault();
      event.target.click();
      return;
    }
    const zone = event.target === container || event.target === map || event.target === timelineViewport;
    const node = event.target.closest("[data-phase],[data-lane]");
    const id = zone ? selected : node?.dataset.phase || node?.dataset.lane;
    if (!id || id === "commit" || id === "monitoring") return;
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
      if (editingPhase !== id) openPhaseEditor(id);
      if (editingPhase !== id) return;
      const options = [...diagram.querySelectorAll('[data-editing] .workflow-steps :is(input[type=checkbox],summary)')]
        .filter(control => control.getClientRects().length);
      const index = options.indexOf(event.target);
      const delta = key === "j" || key === "arrowdown" ? 1 : -1;
      const next = Math.max(-1, Math.min(options.length - 1, index + delta));
      if (options[next]) options[next].focus();
      else closeEditor.focus();
    } else if (key === "g" && !readOnly) {
      event.preventDefault();
      if (!valid()) return;
      if (dependants.has(id) && !draft.phases.build.enabled) return;
      if (editingPhase !== id) openPhaseEditor(id);
      if (editingPhase !== id) return;
      const gate = draft.phases[id].gate;
      const modes = Object.keys(GATES);
      gate.mode = modes[(modes.indexOf(gate.mode) + 1) % modes.length];
      ensureReviewer(gate);
      openPhaseSettings.add(id + "/gate");
      markChanged(true,true);
      renderEditor();
      const summary = diagram.querySelector('[data-editing] [data-step=gate] summary');
      if (summary) summary.focus();
      else closeEditor.focus();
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
      if (tools.open) syncPicker();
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
      if (key === "directory") {
        input.placeholder="Весь проект";
        if(!demo && !readOnly) api(projectPath+"/commands").then(commands=>{
          for(const purpose of ["test","lint"]){
            const available=commands.filter(c=>c.purpose===purpose);
            const name=purpose+"_command";
            if(!available.length && !object[name])continue;
            const label=el("label",purpose==="test"?"Команда тестов":"Команда линтера","graph-field");
            const select=el("select");
            select.add(new Option("Определить автоматически",""));
            for(const cmd of available)select.add(new Option(cmd.argv.join(" "),JSON.stringify([cmd.language,cmd.argv])));
            select.value=object[name] || "";
            if(select.selectedIndex<0)select.add(new Option("Команда недоступна",object[name],true,true));
            select.onchange=()=>{if(select.value)object[name]=select.value;else delete object[name];onChange();};
            label.append(select);parent.append(label);
          }
        }).catch(()=>{});
        input.addEventListener("input",()=>{if(!input.value) delete object.directory;});
      }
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
      parent.append(button("Открыть Epic и Story", async () => { if (await closePhaseEditor()) onEditHierarchy(); }));
    }
  }
  function reviewerName(role) {
    if (Object.hasOwn(lists.reviewers, role)) return lists.reviewers[role];
    return role === "adversarial" ? roleNames.adversarial : role;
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
    const info = task?.factory_version && !readOnly ? "Инструкция фабрики v"+task.factory_version : readOnly ? "Инструкция на момент старта" :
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
    if(task?.factory_version) input.readOnly=true;
    box.append(el("small",task?.factory_version?"Снимок фабрики v"+task.factory_version:
      readOnly?"Снимок запуска":"Инструкция проекта · применяется к новым запускам и задачам фабрики","graph-note"));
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
  let activeSource = draft.preset_name?.startsWith("Шаблон · ") ? "t/" + draft.preset_name.slice(9) : "p/" + draft.preset_name;
  let selectedSource = "", candidate = null, previewGraph = null, firstChoice = false;
  const previewHost = el("div",null,"preset-preview");
  const gallery = el("div",null,"preset-gallery");
  const saved = el("div",null,"preset-saved");
  const choiceStatus = el("span",null,"preset-status");
  const savePanel = el("details",null,"preset-save");
  const apply = button(projectMap ? "Применить к проекту" : "Применить к задаче", acceptSource);
  const close = button("Закрыть", closePicker);
  const router = el("section",null,"graph-extra preset-actions");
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
    if (editingPhase) {
      editingPhase = null;
      transition.close();
    }
    phaseReviewerRoles.clear();
    timelineSelections.clear();
    activeSource = source ?? "p/" + draft.preset_name;
    routerRevision++;
    router.remove();
    schedule();
    drawMap(); drawCompletion();
  }
  function syncPicker() {
    for (const card of tools.querySelectorAll("[data-source]")) {
      card.setAttribute("aria-pressed",String(card.dataset.source === (selectedSource || activeSource)));
    }
    apply.disabled = !candidate;
    apply.hidden = !selectedSource;
    savePanel.hidden = Boolean(selectedSource);
    close.textContent = firstChoice ? "Настроить вручную" : selectedSource ? "Отмена" : "Закрыть";
  }
  function stopPreview() {
    previewGraph?.destroy();
    previewGraph = null;
    previewHost.replaceWith(layout);
    previewHost.replaceChildren();
    mapTools.hidden = false;
    candidate = null;
  }
  function closePicker() {
    sourceGeneration++;
    stopPreview();
    selectedSource = "";
    firstChoice = false;
    tools.open = false;
    onChoosing?.(false);
    queueLinks();
  }
  function openPicker(initial = false) {
    if (!valid()) return false;
    routerRevision++;
    router.remove();
    firstChoice = initial;
    tools.open = true;
    savePanel.open = false;
    onChoosing?.(true);
    choiceStatus.textContent = "Выберите карточку, чтобы увидеть фазы и этапы на карте.";
    syncPicker();
    if (initial) previewSource(activeSource, draft);
    return true;
  }
  function togglePresets(initial = false) {
    if (tools.open) closePicker();
    else openPicker(initial);
  }
  async function previewSource(source, initialConfig) {
    if (tools.open ? !valid() : !openPicker()) return;
    const generation = ++sourceGeneration;
    const before = revision;
    selectedSource = source;
    candidate = null;
    choiceStatus.textContent = "Загружаем шаблон…";
    syncPicker();
    try {
      const key = source.slice(2);
      const value = initialConfig ?? (source==="w/Карта проекта" ? await api(projectPath+"/workflow") : source.startsWith("p/") ? presets[key] :
        await api(templatePath + "&name=" + idPath(key)));
      if (generation !== sourceGeneration) return;
      if (revision !== before) throw Error("Настройки изменились. Выберите шаблон ещё раз.");
      // The preview has its own read-only draft. A pending autosave always sees the real one.
      stopPreview();
      layout.replaceWith(previewHost);
      mapTools.hidden = true;
      previewGraph = mountGraph(previewHost,{config:value, api, preview:true, models:modelData, monitoring, factory,
        projectId:projectId ?? task?.project_id, demo, showFactoryMap:true, toolsHost, showZoomReset, completionHost:el("div")});
      candidate = value;
      const title = source.startsWith("p/") ? presetNames[key]?.split(" · ").at(-1) || "Карта проекта" : key;
      choiceStatus.textContent = "Предпросмотр · " + (title || key);
    } catch (e) {
      if (generation !== sourceGeneration) return;
      stopPreview();
      choiceStatus.textContent = e.message;
    }
    syncPicker();
  }
  async function acceptSource() {
    if (!candidate || !valid()) return;
    try {
      applyConfig(candidate, selectedSource);
      closePicker();
      await flush();
    } catch (e) { sourceError(e); }
  }
  function pick(source) {
    const card = button("",()=>previewSource(source));
    card.dataset.source = source;
    return card;
  }
  async function loadTemplates() {
    templates = await api(templatePath);
    saved.replaceChildren(el("strong","Шаблоны проекта"));
    saved.hidden = !templates.length && !taskId;
    if (taskId) {
      const current = pick("w/Карта проекта");
      current.textContent = "Карта проекта";
      saved.append(current);
    }
    for (const name of templates) {
      const chip = pick("t/"+name);
      chip.textContent = name;
      saved.append(chip);
    }
    syncPicker();
  }
  const phaseCommands = () => PHASES.map(([id, name]) => ({label:"Фаза · " + name, action:() => previewGraph ? previewGraph.selectPhase(id) : selectPhase(id)}));
  function presetCommands() {
    if (readOnly) return [];
    function show(source) {
      previewSource(source);
      tools.scrollIntoView({block:"start"});
    }
    return [...Object.keys(presets).map(key => ({label:presetNames[key] || key, action:() => show("p/" + key)})),
      ...templates.map(name => ({label:"Шаблон · " + name, action:() => show("t/" + name)})),
      {label:"Auto · подобрать граф", action:openRouter}];
  }
  function renderGallery() {
    const descriptions = {
      fast:"Короткий брифинг и план для точечных изменений.",
      standard:"Исследование кода и планирование по BMAD.",
      deep:"Архитектура, Test-First и приёмка.",
      review:"Ревью проекта без изменения кода."
    };
    gallery.replaceChildren();
    for (const [key, config] of Object.entries(presets)) {
      const card = pick("p/" + key);
      const count = PHASES.filter(([id])=>isEnabled(config.phases,id)).length;
      card.append(el("strong",presetNames[key]?.split(" · ").at(-1) || key),
        el("small",count + (count === 1 ? " фаза" : count < 5 ? " фазы" : " фаз")),
        el("span",descriptions[key]));
      gallery.append(card);
    }
    syncPicker();
  }
  function initPicker() {
    const caption = el("div",null,"preset-caption");
    choiceStatus.setAttribute("role","status");
    apply.className = "primary";
    caption.append(el("strong","Выберите шаблон"),choiceStatus,close,apply);
    gallery.textContent = "Загружаем пресеты…";
    saved.hidden = true;
    savePanel.append(el("summary","Сохранить текущий граф как шаблон проекта"));
    const save = el("div",null,"preset-actions");
    const name = el("input");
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
          activeSource = "t/" + title;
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
    savePanel.append(save);
    tools.append(el("summary","Выбор шаблона"), caption, gallery, saved, savePanel);
    syncPicker();
  }
  function openRouter() {
    if (tools.open) closePicker();
    routerRevision++;
    const modules = el("input");
    const proposalBox = el("div");
    const fields = group("Подбор графа агентом");
    modules.placeholder = "Например, frontend, billing";
    field(fields, "Затрагиваемые модули через запятую", modules);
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
        proposalBox.replaceChildren(el("p", result.rationale), button("Применить предложение", () => {
          try { if (valid()) applyConfig(result.config); } catch (e) { sourceError(e); }
        }));
      } catch (e) { proposalBox.replaceChildren(); sourceError(e); }
      finally { suggest.disabled = false; }
    });
    fields.append(suggest,button("Закрыть",()=>{routerRevision++;router.remove();}),proposalBox);
    router.replaceChildren(fields);
    tools.after(router);
    router.scrollIntoView({block:"nearest"});
    modules.focus();
  }

  drawMap(); drawCompletion();
  if (!readOnly) {
    initPicker();
    api("/presets").then(result => { presets = result; renderGallery(); })
      .catch(e=>{ gallery.textContent=e.message; sourceError(e); });
    loadTemplates().catch(sourceError);
    api(promptPath).then(result => { snapshotPrompts = result; })
      .catch(e => { promptError = e.message; })
      .finally(() => {
        map.querySelectorAll(".prompt-record").forEach(renderPrompt);
        modalHelp.refresh();
      });
  }
  return {
    flush, phaseCommands, presetCommands, togglePresets, selectPhase, selectContextStory:transition.selectStory,
    refreshFactoryView:syncFactoryView,
    updateMonitoring(value) {
      monitoring = value;
      previewGraph?.updateMonitoring(value);
      drawMap();
    },
    async refreshPrompts() {
      if (readOnly) return;
      snapshotPrompts=await api(promptPath);
      map.querySelectorAll(".prompt-record").forEach(renderPrompt);
      transition.refresh();
    },
    updatePrompt(phase, role, record) {
      if (readOnly || !snapshotPrompts || task?.factory_version) return;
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
      factoryMap?.destroy();
      previewGraph?.destroy();
      if (preview && toolsHost) mapTools.remove();
      cancelAnimationFrame(linkFrame);
      layoutObserver.disconnect();
      modalHelp.destroy();
      if (modal.open) modal.close();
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
    isEditing:()=>!!editingPhase || !!previewGraph || written!==revision,
    getConfig: () => clone(draft),
    updateRun(value, events = []) {
      const deliveryChanged = JSON.stringify(currentRun?.delivery) !== JSON.stringify(value?.delivery);
      currentRun = value;
      runEvents = events;
      returnHistory=appliedReturns(value,events);
      transition.refreshRun(events);
      if (deliveryChanged) drawCompletion();
      let previousPhase, gateStep;
      returned = null;
      repeated.clear();
      internalReturns.clear();
      activeInternalReturn = null;
      passed.clear();
      completedStories.clear();
      pendingRework.clear();
      for (const [index,event] of events.entries()) {
        if (event.kind==="phase_started") gateStep=null;
        if (event.kind==="call_started" && event.call?.stage==="gate")
          gateStep="reviewer:"+event.call.agent;
        if (event.kind==="decision" && event.payload?.action==="reject") gateStep="human";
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
        if (event.kind !== "transition") continue;
        const source = transitionSource(event,previousPhase);
        const from = PHASES.findIndex(([id]) => id === source);
        // Only the latest confirmed transition can animate a return inside a phase.
        activeInternalReturn = null;
        if (source===event.phase && previousPhase) {
          const step = previousPhase.kind==="phase_rejected" ? gateStep :
            source==="review" ? "clean_runs_required" : null;
          if (step) {
            const key = source+"/"+step;
            internalReturns.add(key);
            if (value?.status==="running" && value.phase===source &&
                (value.story_id==null || value.story_id===event.story_id)) activeInternalReturn=key;
          }
        }
        gateStep=null;
        previousPhase = null;
        if (from<0) continue;
        const to = PHASES.findIndex(([id]) => id === event.phase);
        if (to >= 0 && to === from) repeated.add(event.phase);
        if (to >= 0 && to < from) {
          returned = {from:PHASES[from], to:PHASES[to], story:event.story_id};
          for (const [phase] of PHASES.slice(to, from + 1)) {
            passed.get(phase)?.delete(phase === "approve" ? null : event.story_id ?? null);
          }
        }
      }
      drawMap();
    },
  };
}

