import {isDigits} from "./text-format.js";
import kbSchema from "./knowledge-categories.json" with {type:"json"};
import {effectivePrompts} from "./default-prompts.js";
import projects from "./demo-projects.json" with {type: "json"};
import presets from "./demo-presets.json" with {type: "json"};
import {demoContext,demoModels} from "./demo-context.js";

const stageProgress = {backlog: 0, test_first: 20, build: 40, verify: 60, review: 80, done: 100};

function fail(message, status = 400) {
  throw Object.assign(new Error(message), {status});
}

function localOnly() {
  fail("Это действие доступно в локальном приложении. В демонстрации нет доступа к файлам, Git и агентам.", 403);
}

function requiredText(value, label) {
  if (typeof value !== "string" || !value.trim()) fail("Заполните поле «" + label + "».");
  return value.trim();
}

function taskRecord(projectId, id, prompt) {
  return {
    task: {id, project_id: projectId, prompt},
    hierarchy: {accepted: [], draft: null, revision: 0},
    phases: new Map(),
    config: presets.fast,
  };
}

function hierarchyNode({id, title, description = ""}) {
  return {id, title, description};
}

function seedTask(projectId, task) {
  const record = taskRecord(projectId, task.id, task.title + "\n\n" + task.description);
  record.hierarchy.accepted = task.epics.map(epic => ({
    ...hierarchyNode(epic),
    stories: task.stories.filter(story => story.epicId === epic.id).map(hierarchyNode),
  }));
  for (const story of task.stories) {
    const stage = ["DONE", "MERGED"].includes(story.status) ? "done" : story.phase.toLowerCase().replace("-", "_");
    record.phases.set(story.id, stage);
  }
  return record;
}

function workspaceRow({task, hierarchy, phases}) {
  const tree = hierarchy.draft ?? hierarchy.accepted;
  const stories = tree.flatMap(epic => epic.stories);
  const storyPhases = stories.map(story => [story.id, phases.get(story.id) ?? "backlog"]);
  const progress = storyPhases.reduce((sum, [, phase]) => sum + stageProgress[phase], 0);
  return {
    ...task, epic_count: tree.length, story_count: stories.length,
    progress_sum: progress, story_phases: Object.fromEntries(storyPhases),
    status: !progress ? null : progress === 100 * stories.length ? "done" : "running",
    run_id: null,
  };
}

function updateHierarchy(record, body) {
  const state = record.hierarchy;
  if (body.action === "propose") localOnly();
  if (body.revision !== state.revision) fail("Иерархия изменилась. Загрузите текущую версию.", 409);
  if (body.action === "discard") {
    state.draft = null;
  } else {
    if (!["accept", "save"].includes(body.action)) fail("Неизвестное действие с иерархией.");
    const draft = body.action === "save";
    const epics = draft ? body.epics : body.epics ?? state.draft;
    if (!Array.isArray(epics)) fail("Укажите список Epic.");
    const used = new Set();
    function node(source) {
      if (!source || typeof source !== "object" || Array.isArray(source)) fail("Ожидается узел иерархии.");
      const result = {};
      for (const key of ["id", "title", "description"]) {
        const text = Object.hasOwn(source, key) ? source[key] : "";
        if (typeof text !== "string") fail("Поле «" + key + "» должно быть строкой.");
        result[key] = draft ? text : text.trim();
      }
      if (!draft) {
        if (!result.id || !result.title) fail("Заполните ID и название.");
        if (used.has(result.id)) fail("ID «" + result.id + "» уже используется.");
        used.add(result.id);
      }
      return result;
    }
    const next = epics.map(epic => {
      const result = node(epic);
      if (!Array.isArray(epic.stories)) fail("Укажите список Story.");
      return {...result, stories: epic.stories.map(node)};
    });
    if (draft) state.draft = next;
    else {
      state.accepted = next;
      state.draft = null;
      const storyIds = new Set(next.flatMap(epic => epic.stories.map(story => story.id)));
      for (const id of record.phases.keys()) if (!storyIds.has(id)) record.phases.delete(id);
    }
  }
  state.revision++;
  return state;
}

function projectPrompts(project, query, body) {
  if (body) {
    const {phase, role, text} = body;
    requiredText(text, "Текст промпта");
    const records = project.prompts.filter(row => row.phase === phase && row.role === role);
    let latest = records.at(-1);
    if (latest?.text !== text) {
      latest = {phase, role, text, version: records.length + 1};
      project.prompts.push(latest);
    }
    return {text, version: latest.version};
  }
  if (query.has("phase") || query.has("role")) {
    return project.prompts.filter(row => row.phase === query.get("phase") && row.role === query.get("role"))
      .map(({version, text}) => ({version, text}));
  }
  return effectivePrompts(project.prompts);
}

function projectCommands(project, body) {
  if (!body) return [...project.commands.values()];
  const {language, purpose, argv} = body;
  requiredText(language, "Язык");
  requiredText(purpose, "Назначение");
  requiredText(argv?.[0], "Команда");
  const row = {project_id: project.info.id, language, purpose, argv};
  project.commands.set(JSON.stringify([language, purpose]), row);
  return row;
}

function tariffRecords(tariffs, body) {
  if (!body) return [...tariffs.values()];
  const row = {...body, cached_input_usd_per_1k: body.cached_input_usd_per_1k ?? body.input_usd_per_1k};
  requiredText(row.model, "Модель");
  for (const field of ["input_usd_per_1k", "output_usd_per_1k", "cached_input_usd_per_1k"]) {
    const amount = String(row[field]).split(".");
    if (amount.length > 2 || !amount.every(isDigits)) fail("Укажите неотрицательный тариф.");
  }
  const key = JSON.stringify([row.model, row.effective_from]);
  const prev = tariffs.get(key);
  if (prev && ["input_usd_per_1k", "output_usd_per_1k", "cached_input_usd_per_1k"]
    .some(field => prev[field] !== row[field])) fail("Тариф на эту дату уже задан.");
  tariffs.set(key, row);
  return null;
}

/** One isolated page session. All input and output cross the same value boundary as HTTP JSON. */
export async function createDemoApi() {
  const projectRecords = new Map(), taskRecords = new Map(), tariffs = new Map();
  let nextNumber = 1;
  for (const {tasks, ...info} of projects) {
    const records = tasks.map(task => seedTask(info.id, task));
    for (const record of records) {
      taskRecords.set(record.task.id, record);
      nextNumber = Math.max(nextNumber, Number(record.task.id.slice(4)) + 1);
    }
    projectRecords.set(info.id, {info: {...info, available: true}, tasks: records,
      commands: new Map(), prompts: [], templates: new Map()});
  }

  function projectFor(id) {
    return projectRecords.get(id) ?? fail("Демонстрационный проект не найден.", 404);
  }

  function route(path, body) {
    const url = new URL(path, "https://demo.invalid");
    const [resource, id, endpoint] = url.pathname.slice(1).split("/").map(decodeURIComponent);
    const query = url.searchParams;
    if (resource === "session" && !body) return {token: "demo"};
    if (resource === "presets" && !body) return presets;
    if (resource === "models" && !body) return demoModels;
    if (resource === "analytics" && !body) return {
      total: {calls: 0, input_tokens: 0, output_tokens: 0, unknown_input_calls: 0,
        unknown_output_calls: 0, known_cost_usd: "0", cost_complete: true}, groups: [],
      returns: {verify: 0, review: 0, approve: 0},
    };
    if (resource === "tariffs") return tariffRecords(tariffs, body);
    if (resource === "templates") {
      const templates = projectFor(body?.project_id ?? query.get("project_id")).templates;
      if (body) {
        templates.set(requiredText(body.name, "Название шаблона"), body.config);
        return body.config;
      }
      if (!query.has("name")) return [...templates.keys()].sort();
      return templates.get(query.get("name")) ?? fail("Шаблон не найден.", 404);
    }
    if (resource === "projects") {
      if (!id) {
        if (body) localOnly();
        return [...projectRecords.values()].map(project => project.info);
      }
      const project = projectFor(id);
      if (endpoint === "knowledge") {
        project.knowledge ??= {format:kbSchema.format,revision:0,skipped:{},rules:[]};
        if(body) {
          if(body.revision!==project.knowledge.revision) fail("База изменилась. Откройте её заново.",409);
          if(!Array.isArray(body.rules) || body.rules.some(r=>!r || !Object.hasOwn(kbSchema.categories,r.category)))
            fail("Выберите категорию записи базы знаний");
          project.knowledge.rules=structuredClone(body.rules);
          project.knowledge.revision++;
        }
        return project.knowledge;
      }
      if(endpoint==="knowledge-proposal") localOnly();
      if(endpoint==="context" && body) return demoContext({factory:true,task:{prompt:"⟨Задача фабрики после Intake⟩"},
        hierarchy:{accepted:[]}},project.prompts,body,project.knowledge);
      if (endpoint === "workflow") {
        if (body) project.workflow = structuredClone(body.config);
        return project.workflow ?? presets.fast;
      }
      if (endpoint === "factory-board") return {tasks:[],other:project.tasks.map(workspaceRow),versions:[],occupied:0,
        options:project.factory || {phase_enabled:false},config:project.workflow ?? presets.fast,runtime:{status:project.factory?.phase_enabled?"idle":"off"}};
      if (endpoint === "factory-control") localOnly();
      if (endpoint === "factory-phase") return project.factory || {phase_enabled:false};
      if (endpoint === "factory-preview") localOnly();
      if (endpoint === "factory") {
        const defaults={phase_enabled:false,notifications:false,rules:[],unmatched:"inherit",enabled:false,mode:"create",interval:30,limit:10,source:"project",
          model:"",branch:"",location:"",instructions:"Проверь выбранные источники и найди подтверждённые дефекты."};
        if(body) {
          if(body.create_only && project.factory) fail("Фабрика уже создана.",409);
          project.factory = {...defaults,...project.factory,...body.options};
          project.info.factory_enabled=project.factory.phase_enabled;
          project.info.factory_name=project.factory.name;
        }
        return {options:project.factory ?? defaults,
          config:project.workflow ?? presets.fast,checks:[],tasks:[],connected:false};
      }
      if (endpoint === "factory-check" || endpoint === "factory-notify" || endpoint === "factory-template") localOnly();
      if (endpoint === "tasks") {
        if (!body) return project.tasks.map(record => record.task);
        const prompt = requiredText(body.prompt, "Название задачи");
        const taskId = "TSK-" + String(nextNumber++).padStart(3, "0");
        const record = taskRecord(id, taskId, prompt);
        if(project.workflow) record.config=structuredClone(project.workflow);
        project.tasks.push(record);
        taskRecords.set(taskId, record);
        return record.task;
      }
      if (endpoint === "workspace" && !body) return project.tasks.map(workspaceRow);
      if (endpoint === "commands") return projectCommands(project, body);
      if (endpoint === "prompts") return projectPrompts(project, query, body);
    }
    if (resource === "tasks") {
      const record = taskRecords.get(id) ?? fail("Демонстрационная задача не найдена.", 404);
      if (!endpoint && !body) return record.task;
      if (endpoint === "runs" && !body) return [];
      if (endpoint === "context" && body) return demoContext(record, projectFor(record.task.project_id).prompts, body, projectFor(record.task.project_id).knowledge);
      if (endpoint === "hierarchy") return body ? updateHierarchy(record, body) : record.hierarchy;
      if (endpoint === "config") {
        if (body) record.config = body.config;
        return record.config;
      }
    }
    localOnly();
  }

  return async (path, body) => structuredClone(route(path, structuredClone(body)));
}
