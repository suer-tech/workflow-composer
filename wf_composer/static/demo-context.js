import {effectivePrompts} from "./default-prompts.js";
// Illustrative inputs for the hosted, in-memory demo. Local previews use the Python runner's builders.
import piSample from "./demo-pi.json" with {type: "json"};
import {isEnabled,phaseNames} from "./transition-plan.js";

export const demoModels = [
  {id:"pi/openai-codex/gpt-6-luna",display_name:"Pi · openai-codex/gpt-6-luna",default:true,levels:["off","minimal","low","medium","high","xhigh","max"],max_tokens:128000},
  {id:"pi/openai/gpt-4.1",display_name:"Pi · openai/gpt-4.1",levels:[],temperature:true,max_tokens:32768},
  {id:"gpt-6-luna",display_name:"Codex CLI · gpt-6-luna",levels:["low","medium","high","xhigh","max"]},
  {id:"o3",display_name:"Codex CLI · o3",levels:["low","medium","high"]},
  {id:"codex",display_name:"Codex CLI · codex"}
];

export function demoContext(record, prompts, spec) {
  const {config,source,target,scenario,gate,reviewer,story_id,pending} = spec;
  const phases = config.phases, names = Object.keys(phases);
  const scope = target === "complete" ? "build" : target;
  const settings = phases[scope].settings;
  const owner = phases[scope];
  const before = names.slice(0,names.indexOf(source) + Number(scenario !== "incoming"));
  if (source === "build" && ["review","approve","complete"].includes(target)) before.push("verify");
  if (gate && !before.includes(target)) before.push(target);
  const has = key=>before.includes(key) && isEnabled(phases,key) &&
    (scenario !== "next" || ["enrich","architect","plan"].includes(key));
  const task = record.task.prompt;
  const story = record.hierarchy.accepted.flatMap(e=>e.stories).find(s=>s.id===story_id) ??
    {id:record.task.id,title:task,description:task};
  const scoped = ["test_first","build","verify"].includes(target) || target === "review" && phases.build.enabled;
  const files = new Map(), parts = [];
  if (has("enrich")) {
    const s = phases.enrich.settings;
    let pack = task;
    if (s.use_glossary) pack += "\n\n## Project glossary\n⟨Глоссарий проекта⟩";
    if (s.briefing) {
      pack = "# Brief\n\n"+pack+"\n\n⟨Брифинг · "+s.depth+" · "+s.respondent+"⟩";
      files.set("brief.md",pack);
    }
    if (s.use_kb) pack += "\n\n## Project architectural rules\n⟨Правила из базы знаний⟩";
    if (s.code_research) pack = "⟨Результат исследования кода · context_pack.md⟩";
    files.set("context_pack.md",pack);
  }
  if (spec.output) return {files:Object.fromEntries(files),notes:[]};
  if (has("architect")) files.set("architecture.md","⟨Техническое решение"+(phases.architect.settings.mermaid?" и диаграмма Mermaid":"")+"⟩");
  if (has("plan")) files.set("plan.md","⟨План · "+phases.plan.settings.engine+"⟩");
  if (has("test_first")) {
    files.set("test_design.md","⟨Тесты⟩");
    if (phases.test_first.settings.cfg) files.set("test_paths.md","⟨Схема тестов⟩");
  }
  if (spec.step === "tests") files.set("test_paths.md","⟨Граф путей Test-First⟩");
  if (has("build")) {files.set("changes.json","⟨Изменения⟩");files.set("implementation.md","⟨Реализация⟩");}
  if (has("verify")) files.set("verify.json","⟨Результаты Verify · "+(phases.verify.settings.checks.join(", ")||"без команд")+"⟩");
  if (has("review")) files.set("review.json","⟨Заключение Review⟩");
  function add(label,source,text,before="\n\n",artifact=null) {
    if (text || label === "Инструкция роли" || label === "Замечания") parts.push({label,source,text:text || "",before:parts.length ? before:"",artifact});
  }
  function file(name,source) {add(name,source,files.get(name),"\n\n",name);}
  const instructions = effectivePrompts([...prompts,...pending])[scope];
  const get = role=>instructions?.[role]?.text;
  add("Инструкция роли",reviewer||scope,reviewer ? get("reviewer:"+reviewer)||get("reviewer") : get("executor"));
  add("Задача","Task","Task: "+task);
  if (scoped) add("Текущая Story","JSON","Current story: "+JSON.stringify(story));
  const command = target==="verify" && !reviewer && (!settings.post_code || phases.test_first.enabled);
  const checkSources = gate && reviewer==="judge" && ["architect","plan"].includes(target);
  if (!command && (scoped || target==="review" || checkSources)) file("context_pack.md","Enrich");
  if (checkSources && target==="plan") file("architecture.md","Architect");
  if (!command && ["test_first","build","verify","review"].includes(scope)) {
    file("plan.md","Plan");
    file("architecture.md","Architect");
  }
  const feedback = {defect:"⟨Замечания "+phaseNames[source]+" для исправления⟩",
    reject:"⟨Причина отклонения результата фазы⟩",rework:"⟨Замечания при приёмке⟩"};
  add("Замечания","Возврат",feedback[scenario]);
  if (gate) {
    add("Задание ревьюеру",reviewer,"Assess this phase output as "+reviewer+
      '. Return only JSON {"verdict":"pass" or "reject","feedback":"...","findings":true or false}.');
    if(target==="enrich" && reviewer==="judge") add("Спорные требования","Enrich","Проверь происхождение требований. Для каждого спорного дополнения укажи решение keep или drop и основание в массиве scope.");
    if(reviewer==="judge" && ["enrich","architect","plan","test_first"].includes(target))
      add("Соразмерность","Судья","Проверь повторы и расширение объёма. Для безвредных повторов дай рекомендацию без нового цикла.");
    const artifact = {enrich:"context_pack.md",architect:"architecture.md",plan:"plan.md",
      review:"review.json",verify:"verify.json"}[target];
    const value = files.get(artifact);
    const result = artifact?.endsWith(".md") ? JSON.stringify({text:value}) : value;
    add("Результат фазы",scope,result || "⟨Результат фазы⟩","\n",artifact);
    if (target==="architect" && settings.use_kb) add("Правила проекта","База знаний","⟨Архитектурные правила⟩");
  }
  else if (target==="architect" || target==="plan") {
    if (target==="plan") {
      const engine = settings.engine==="plan.md" ? "markdown" : settings.engine;
      const instruction = engine==="markdown" ?
        "Write an actionable Markdown plan with ordered changes, target files and acceptance checks." : "⟨Инструкции "+engine+"⟩";
      add("Правила планирования",engine,"Planning engine: "+engine+".\n"+instruction+"\n\nReturn the resulting plan as Markdown.");
    } else {
      add("Задание архитектору","Architect","Produce a technical design in Markdown grounded in the task and actual project."+
        (settings.mermaid ? " Include a fenced mermaid diagram describing the design." : ""));
    }
    add("Соразмерность",target,"Сохрани все требования и проверки. Ссылайся на предыдущие документы без копирования. Подбирай детализацию по сложности и рискам.");
    add("Текст задачи","Task",task);
    file("context_pack.md","Enrich");
    if (target==="plan") file("architecture.md","Architect");
    if (target==="architect" && settings.use_kb) add("Правила проекта","База знаний","⟨Архитектурные правила⟩");
  } else if (target==="review") {
    if (reviewer==="adversarial") add("Перепроверка",target,"Challenge these findings against the actual code using static evidence.\n⟨Заключения ревьюеров⟩");
    else add("Задание ревьюеру",target,(scoped?"Review the current story changes as ":"Review the existing project as ")+reviewer+". Use read-only static evidence.");
    if (scoped && reviewer==="adversarial" && files.get("verify.json")) file("verify.json","Verify");
    if (scoped && reviewer!=="adversarial") {
      add("Данные Story","JSON","Story:\n"+JSON.stringify(story,null,2),"\n");
      if (reviewer==="architecture_compliance") file("context_pack.md","Enrich");
      add("verify.json","Verify","Verification evidence:\n"+(files.get("verify.json")||"{}"),"\n","verify.json");
    }
    add("Формат ответа","Review",'Return only JSON {"verdict":"pass" or "reject","feedback":"reason"}.',"\n");
  } else {
    const instruction = {
      enrich:settings.briefing?"Interview the task owner.":"Act as Code Researcher.",
      build:"Implement this story in the worktree using its plan, tests and feedback. Preserve unrelated work. Do not commit.",
      verify:settings.post_code && !phases.test_first.enabled ? "Write runnable tests for the story in this worktree." :
        "Propose the argv of a local foreground check. Return only JSON with argv as a nonempty array. Do not execute the command.",
      test_first:settings.cfg && spec.step!=="tests"?"Design tests for the story. Return a Mermaid flowchart.":"Write runnable tests for the story in this worktree.",
      complete:"Write one Conventional Commits subject line for the accepted work.\n"+task+"\nChanged files: ⟨Файлы⟩",
    };
    add("Задание",target,instruction[target]);
    if (scoped) add("Данные Story","JSON",JSON.stringify(story,null,2),"\n");
    if (spec.step === "tests") add("test_paths.md","Test-First","Test paths:\n"+files.get("test_paths.md"),"\n","test_paths.md");
    if (target==="build" && settings.browser_tool) add("Работа с браузером","Build","⟨Инструкция по использованию браузера⟩");
  }
  const writable = !reviewer && (target === "build" || (target === "verify" && settings.post_code && !phases.test_first.enabled) || (target === "test_first" && (!settings.cfg || spec.step==="tests")));
  const diff = !command && phases.build.enabled && ["build","verify","review","approve"].includes(target);
  const recipient = reviewer ? (gate ? "gate:" : "reviewer:") + reviewer : "executor";
  const model = (reviewer ? owner.gate.reviewer_models[reviewer]||owner.gate.model : owner.model) || demoModels[0].id;
  const usingPi = model.startsWith("pi/");
  const parameters = {...owner.model_options?.[recipient]};
  if (command) {
    parameters.session = "fresh";
    files.clear();
  }
  if (!usingPi) {
    for (const key of Object.keys(parameters)) if (!["timeout","thinking","session"].includes(key)) delete parameters[key];
  }
  const muted = parameters.disabled_tools || [];
  const definitions = piSample.definitions.filter(tool => {
    if (muted.includes(tool.name)) return false;
    if (tool.name === "read_artifact") return files.size;
    if (tool.name === "project_diff") return diff;
    return writable || !["edit","write"].includes(tool.name);
  }).map(tool => {
    if (tool.name !== "read_artifact") return tool;
    const sample = structuredClone(tool);
    sample.parameters.properties.name.enum = [...files.keys()];
    return sample;
  });
  const system = (writable ? piSample.write : piSample.read).split("\n").filter(line =>
    !muted.some(name => line.startsWith("- "+name+":") || line.startsWith("- Use "+name+" "))).join("\n");
  const pi = usingPi ? {system, definitions, thinking:parameters.thinking} : undefined;
  const disabled = owner.input_exclusions?.[recipient] || [];
  const keys = {"Инструкция роли":"instruction","Задача":"task","Текст задачи":"task","Текущая Story":"story",
    "Данные Story":"story","Правила проекта":"rules","Замечания":"feedback"};
  const rows = [], seen = new Map(), included = [];
  for (const p of parts) {
    const key = p.label === "Результат фазы" ? null : keys[p.label] || p.artifact;
    const row = {key,label:p.label,source:p.source};
    rows.push(row);
    if (!p.text || disabled.includes(key)) {
      Object.assign(row,{disabled:disabled.includes(key),empty:!p.text});
      continue;
    }
    const identity = key === "task" ? task.trim() : key === "story" ? JSON.stringify(story) : p.text.trim();
    if (seen.has(identity)) {row.duplicate = seen.get(identity); continue;}
    if (disabled.includes("task") && task.trim() && p.text.includes(task.trim())) row.contains_task = true;
    row.index = included.length;
    seen.set(identity,row.index);
    if (!included.length) p.before = "";
    included.push(p);
  }
  return {demoWindow:200000,pi,parts:included,assembly:{rows,recipient},excluded:[...files.keys()].filter(name=>!included.some(p=>p.artifact===name)),
    model,parameters,runtime:usingPi ? "pi" : "cli", tools:pi?.definitions.map(t=>t.name),
    resumed:parameters.session !== "fresh" && scoped && !reviewer && (spec.step === "tests" || has("build") || has("test_first"))};
}
