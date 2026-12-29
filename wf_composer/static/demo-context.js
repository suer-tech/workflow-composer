import kbSchema from "./knowledge-categories.json" with {type:"json"};
import evidencePolicy from "./evidence-policy.json" with {type:"json"};
import branchPolicy from "./branch-policy.json" with {type:"json"};
import {effectivePrompts} from "./default-prompts.js";
import {storyReadRequiresArtifact,storyTools} from "./story-tools.js";
// Illustrative inputs for the hosted, in-memory demo. Local previews use the Python runner's builders.
import piSample from "./demo-pi.json" with {type: "json"};
import {isEnabled,phaseNames,qualityRoutes,environmentPhase,environmentTitle} from "./transition-plan.js";

export const demoModels = [
  {id:"pi/openai-codex/gpt-6-luna",display_name:"Pi · openai-codex/gpt-6-luna",default:true,levels:["off","minimal","low","medium","high","xhigh","max"]},
  {id:"pi/openai/gpt-4.1",display_name:"Pi · openai/gpt-4.1",levels:[],temperature:true},
  {id:"gpt-6-luna",display_name:"Codex CLI · gpt-6-luna",levels:["low","medium","high","xhigh","max"]},
  {id:"o3",display_name:"Codex CLI · o3",levels:["low","medium","high"]},
  {id:"codex",display_name:"Codex CLI · codex"}
];

export function demoContext(record, prompts, spec, knowledge) {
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
  const routeStep = target==="enrich" && ["route","route_gate"].includes(spec.step);
  const diagnosis = "⟨Диагноз, факты, ограничения и заключение судьи⟩";
  const recipient = reviewer ? (gate?"gate:":"reviewer:")+reviewer : "executor";
  const disabled = owner.input_exclusions?.[recipient] || [];
  const setupPhase = environmentPhase(phases);
  const setup = target===setupPhase && !reviewer && spec.step==="environment_setup";
  const classification = target==="build" && !reviewer && spec.step==="classification";
  const command = target==="verify" && !reviewer && spec.step==="command";
  const postCode = target==="verify" && !reviewer && spec.step==="tests";
  const choosingScope = target==="verify" && !reviewer && spec.step==="verify_scope";
  const replay = target==="verify" && !reviewer && spec.step==="incident_replay";
  const mapping = target==="verify" && !reviewer && spec.step==="update_map";
  const updateMap = isEnabled(phases,"verify") && phases.verify.settings.update_map;
  const hasMap = updateMap || isEnabled(phases,"test_first") && phases.test_first.settings.cfg;
  const returnReason = "При повторном возврате перепроверь первопричину и сравни способы исправления. " +
    "При переходе вперёд после нескольких возвратов обоснуй устранение общей причины и приемлемость риска. " +
    (isEnabled(phases,"enrich") ? "При сомнениях в диагнозе рассмотри Enrich. " : "") +
    (isEnabled(phases,"architect") ? "При неудаче подхода рассмотри Architect, даже если его пропустили в начале. " : "") +
    "Для повторного возврата укажи reviewed_attempt. После нескольких отклонений и при возврате, и при принятии " +
    "добавь reviewed_attempts с ID последней и хотя бы одной более ранней попытки. Сравни их результаты. " +
    "Объясни, что изменилось и как это проверить.";
  if (mapping && !updateMap) return {inactive:"Этап «Обновление карты ветвлений» выключен."};
  const verifyAnalysis = target==="verify" && !reviewer && !command && !postCode && !setup && !choosingScope && !mapping && !replay;
  const reviewAnalysis = target==="review" && !reviewer && spec.step==="review_analysis";
  const analysis = replay || verifyAnalysis || reviewAnalysis;
  const story = record.hierarchy.accepted.flatMap(e=>e.stories).find(s=>s.id===story_id) ??
    {id:record.task.id || "⟨ID задачи⟩",...(disabled.includes("task") ? {description:task} : {})};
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
    if (s.use_kb && knowledge?.rules?.length && !phases.enrich.input_exclusions?.executor?.includes("rules"))
      pack += "\n\n⟨Выводы Enrich по применимым правилам и ссылки на источники⟩";
    if (s.code_research) pack = "⟨Результат исследования кода · context_pack.md⟩";
    files.set("context_pack.md",pack);
    if (record.factory) {
      if (s.ocr_agent) files.set("diagnosis.md",diagnosis);
      if (["architect","plan","test_first","build","verify","review"].some(key=>phases[key]?.enabled))
        files.set("route.md","⟨Выбранный маршрут, основания и решение проверяющего⟩");
    }
  }
  if (spec.output) return {files:Object.fromEntries(files),notes:[]};
  if (has("architect")) files.set("architecture.md","⟨Техническое решение"+(phases.architect.settings.mermaid?" и диаграмма Mermaid":"")+"⟩");
  if (has("plan")) files.set("plan.md","⟨План · "+phases.plan.settings.engine+"⟩");
  if (setup) files.set("environment-1-1.log","⟨Результат сбора тестов при наличии⟩");
  if (setupPhase && !setup && !command && (target===setupPhase || has(setupPhase)))
    files.set("environment.json","⟨Профиль проверок, установленные зависимости и ограничения⟩");
  if (has("test_first")) {
    files.set("test_design.md","⟨Тесты⟩");
    if (phases.test_first.settings.cfg) files.set("test_paths.md","⟨Схема тестов⟩");
  }
  if (target==="test_first" && spec.step==="tests") files.set("test_paths.md","⟨Граф путей Test-First⟩");
  if (has("build")) {files.set("changes.json",JSON.stringify({changed_paths:["⟨Изменённые файлы Story⟩"]}));files.set("implementation.md","⟨Реализация⟩");}
  if (classification) files.set("implementation.md","⟨Итог реализации⟩");
  if (updateMap && (has("verify") || verifyAnalysis || choosingScope || postCode))
    files.set("test_paths.md","⟨Карта ветвлений после сверки с реализацией⟩");
  if ((has("verify") || verifyAnalysis || choosingScope) && phases.verify.settings.post_code && !phases.test_first.enabled)
    files.set("test_design.md","⟨Описание тестов⟩");
  if (has("verify") || verifyAnalysis) {
    const checks=phases.verify.settings.checks;
    if (checks.some(c=>["test","lint"].includes(c))) files.set("check-scope.json","⟨Охват изменений, выбранные тесты, линтер и обоснование⟩");
    files.set("verify.json","⟨Результаты Verify · "+(checks.join(", ")||"без команд")+"⟩");
    checks.forEach((key,i)=>files.set("verify-check-"+(i+1)+"-output.log","⟨Вывод команды · "+key+"⟩"));
    if (has("verify")) files.set("verify-decision.json","⟨Маршрут и обоснование исполнителя Verify⟩");
  }
  if (has("review")) files.set("review.json","⟨Заключение Review⟩");
  function add(label,source,text,before="\n\n",artifact=null) {
    if (text || label === "Инструкция роли" || label === "Замечания") parts.push({label,source,text:text || "",before:parts.length ? before:"",artifact});
  }
  function file(name,source) {add(name,source,files.get(name),"\n\n",name);}
  const instructions = effectivePrompts([...prompts,...pending])[scope];
  const get = role=>instructions?.[role]?.text;
  const shared=target==="enrich" && !reviewer && owner.model_options?.executor?.session==="continue";
  if (spec.step==="knowledge" && (!knowledge?.rules?.length || owner.input_exclusions?.executor?.includes("rules")))
    return {inactive:"Нет доступных правил для отбора. Запрос к модели не требуется."};
  const independent=target==="enrich" && spec.step==="independent";
  const causal=target==="enrich" && spec.step==="cause_analysis";
  const followup=shared && (causal || spec.step==="ocr_research" || spec.step==="knowledge" && settings.briefing);
  if(!followup && !classification && !setup && !mapping && !replay && !choosingScope && target!=="complete") add("Инструкция роли",reviewer||scope,reviewer ? get("reviewer:"+reviewer)||get("reviewer") : get("executor"));
  if(!followup) add("Задача","Task","Task: "+task);
  const policy=[evidencePolicy.general,evidencePolicy.history,evidencePolicy.priority];
  if (phases.enrich.enabled && phases.enrich.settings.ocr_agent) policy.push(evidencePolicy.ocr);
  if (hasMap) {
    policy.push(branchPolicy.story);
    if (phases.enrich.settings.ocr_agent) policy.push(branchPolicy.ocr);
    if (!updateMap && ["verify","review"].includes(target)) policy.push(branchPolicy.read_only);
  }
  add("Основания решения","Composer",policy.join(" "));
  if (scoped) add("Текущая Story","JSON","Current story: "+JSON.stringify(story));
  const checkSources = gate && ["architect","plan"].includes(target);
  if (!setup && !command && (scoped || target==="review" || checkSources)) file("context_pack.md","Enrich");
  if (!setup && !command && !classification && !["enrich","complete"].includes(target)) file("route.md","Enrich");
  if (checkSources && target==="plan") file("architecture.md","Architect");
  if (!setup && !command && ["test_first","build","verify","review"].includes(scope)) {
    file("plan.md","Plan");
    file("architecture.md","Architect");
  }
  if (!classification) file("environment.json",environmentTitle);
  if ((target==="build" && !classification) || (target==="review" && ["test_completeness","adversarial"].includes(reviewer)) ||
      analysis || mapping || choosingScope || (gate && target==="verify"))
    file("test_design.md","Test-First / Verify");
  if (gate && target==="test_first") file("test_paths.md","Test-First");
  if (target==="build" && !classification || hasMap && (target==="review" || target==="verify" && !command))
    file("test_paths.md","Карта ветвлений Story");
  if (target==="build" && !classification && !reviewer && (updateMap || files.has("test_paths.md")))
    add("Карта ветвлений","Build","Используй доступную карту Story как ориентир. Карту не изменяй.");
  if (updateMap && choosingScope)
    add("Охват ветвлений","Verify","Выбери тесты на каждый затронутый исход карты. Объясни пробелы.");
  if (updateMap && (verifyAnalysis || target==="verify" && reviewer))
    add("Сверка с картой","Verify","Сопоставь исходы карты с кодом, утверждениями тестов и результатами на этой версии.");
  if (updateMap && target==="review")
    add("Сверка с картой","Review","При ошибке в карте укажи конкретный переход и верни Story в Verify для исправления карты (route=verify).");
  if (analysis || replay || mapping || choosingScope || gate && ["build","verify"].includes(target)) file("implementation.md","Build");
  if (target==="review" || replay || verifyAnalysis || gate && target==="verify") file("check-scope.json","Verify");
  if (analysis || gate && ["review","verify"].includes(target)) file("verify.json","Verify");
  if (!command && scoped && ["review","verify"].includes(target))
    add("Изменения Build","Build",files.get("changes.json"),"\n\n","changes.json");
  const feedback = {defect:"⟨Замечания "+phaseNames[source]+" для исправления⟩",
    reject:"⟨Причина отклонения результата фазы⟩",rework:"⟨Замечания при приёмке⟩"};
  add("Замечания","Возврат",feedback[scenario]);
  if (replay) {
    add("Задание","Verify","Воспроизведение инцидента. Сверь исходный случай до и после правки. Укажи различия и пробелы проверки. Для запуска агента и локальной проверки нужен локальный сеанс.");
  } else if (mapping) {
    add("Задание","Verify","Достроить карту ветвлений. Сверь условные переходы с diff Build и затронутыми вызовами. Учти замечания Review. Обнови или создай test_paths.md, сохрани ожидаемые исходы и отметь пробелы в тестах. Верни полную диаграмму Mermaid. Файлы проекта не меняй.");
  } else if (setup) {
    add("Задание","Composer","Подготовка окружения. Сверь выбранные проверки с файлами проекта и результатами сбора тестов. Не запускай команды и не меняй код. Верни действие ready, install или human с обоснованием. Для установки укажи недостающие пакеты и места их объявления.");
    add("Профиль проверок","Composer",JSON.stringify({checks:phases.verify.settings.checks,
      facts:"⟨Команды, зависимости и результаты подготовки⟩"},null,2));
  } else if (independent) {
    files.clear();
    add("Независимый анализ","Enrich","Сделай самостоятельный вывод по исходной задаче и источникам. Определи первое отклонение и условие, которое его допускает. Проверь альтернативы. Журнал и предыдущие заключения недоступны.");
    if(settings.ocr_agent) add("Сбор данных OCR","Enrich",settings.ocr_prompt);
  } else if (causal) {
    add("Задание","Enrich","Сопоставь факты и требования. Покажи путь данных по шагам и первую потерю информации. Сравни исправление у источника с обработкой последствий. Обоснуй маршрут. Верни context_pack.md.");
    add("Исследование","Enrich","⟨Основное исследование⟩");
    if(settings.cause_analysis==="independent") add("Независимое заключение","Enrich","⟨Сопоставить выводы и проверить расхождения⟩");
  } else if (routeStep) {
    add(reviewer ? "Задание ревьюеру" : "Задание","Выбор маршрута",reviewer ?
      "Оцени предложенный маршрут и достаточность доказательств. Объясни, какие пробелы влияют на вывод." :
      "Выбери дальнейшее действие по исходному событию и текущей версии проекта. Обоснуй выбор проверенными фактами.");
    add("Контекст Enrich","Принятый результат","⟨Итог Enrich⟩");
    add("Сопоставление","Composer","⟨Сравнение версий, статистика, похожие обработки⟩");
    if (settings.ocr_agent) add("Проверка исходных данных","Enrich",diagnosis,"\n\n","diagnosis.md");
    if (reviewer) add("Результат фазы","Выбор маршрута","⟨Предложенный маршрут, диагноз и основание⟩");
  } else if (gate && spec.step==="ocr_gate") {
    add("Задание ревьюеру",reviewer,"Проверь диагноз OCR до решения о закрытии или продолжении. Верни pass или reject с обоснованием.");
    add("Критерии проверки диагноза","Enrich","Сопоставь сообщение, вывод, факты и правила профиля. Объясни, достаточно ли данных для решения и как на него влияют пробелы и новые факты.");
    add("Результат фазы","Диагностика OCR","⟨Вердикт, обоснование, проверенные факты и ограничения⟩");
  } else if (gate) {
    add("Задание ревьюеру",reviewer,"Assess this phase output as "+reviewer+
      '. Return only JSON {"verdict":"pass" or "reject","feedback":"...","findings":true or false}.');
    if(["verify","review"].includes(target)) add("Проверка решения","Composer",
      "Проверь основание выбора фазы. Сверь прошлые попытки, обоснование смены или сохранения подхода и предложенную проверку.");
    if(target==="build" && reviewer==="judge") {
      const routes=["build","enrich","architect"].filter(p=>isEnabled(phases,p));
      if(routes.length>1) add("Маршрут доработки","Судья Build",
        "При повторном отклонении этой Story добавь к reject поле route, одно из "+routes.join(", ")+". "+
        "Объясни основание в feedback. При pass маршрут не нужен. "+returnReason);
    }
    if(target==="enrich" && reviewer==="judge") add("Спорные требования","Enrich","Проверь происхождение требований. Для каждого спорного дополнения укажи решение keep или drop и основание в массиве scope.");
    if(target==="enrich" && reviewer==="judge" && settings.use_kb && knowledge?.rules?.length)
      add("Проверка оснований","Судья","Если единственное основание обязательного требования — текущее поведение кода или совет из базы, верни reject и попроси отделить наблюдаемое поведение от ожидаемого.");
    if(reviewer==="judge" && ["enrich","architect","plan","test_first"].includes(target))
      add("Соразмерность","Судья","Проверь повторы и расширение объёма. Для безвредных повторов дай рекомендацию без нового цикла.");
    if(target==="verify") add("Проверка маршрута","Verify","Проверь, подтверждают ли результаты команд вывод исполнителя и выбранный следующий шаг.");
    const artifact = {enrich:"context_pack.md",architect:"architecture.md",plan:"plan.md",
      test_first:"test_design.md",build:"changes.json",review:"review.json",verify:"verify-decision.json"}[target];
    const value = files.get(artifact);
    const result = artifact?.endsWith(".md") ? JSON.stringify({text:value}) : value;
    add("Результат фазы",scope,result || "⟨Результат фазы⟩","\n",artifact);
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
  } else if (analysis) {
    if (reviewAnalysis) add("Заключения","Review","⟨Заключения, разногласия и результаты проверок⟩");
    add("Задание",target,reviewAnalysis ?
      "Сопоставь замечания ревьюеров с изменениями и проверками. Обоснуй следующий шаг." :
      "Устранена ли первопричина? Выполнены ли критерии приёмки? Появились ли регрессии? Какие риски блокируют завершение и почему? Ответь в reason по фактам текущей версии.");
    if (verifyAnalysis) add("Сопутствующие дефекты","Verify",
      "В follow_ups предложи отдельные задачи только для подтверждённых дефектов за границами Story. Исключи дубли и гипотезы.");
    add("Доступные маршруты","Composer",qualityRoutes(phases,target).join(", ")+
      (verifyAnalysis && !phases.review.enabled ? ". Для перехода дальше используй review." : ""));
    add("Обоснование перехода","Composer",returnReason);
    add("Решение",target,'Начни ответ с JSON {"route":"ключ одного доступного маршрута","reason":"обоснование"}.');
  } else if (target==="review") {
    if (reviewer==="adversarial") add("Перепроверка",target,"Challenge these findings against the actual code using static evidence.\n⟨Заключения ревьюеров⟩");
    else add("Задание ревьюеру",target,(scoped?"Review the current story changes as ":"Review the existing project as ")+reviewer+". Use read-only static evidence.");
    if (scoped && reviewer==="adversarial" && files.get("verify.json")) file("verify.json","Verify");
    if (scoped && reviewer==="adversarial") {
      add("Маршрут","Review","Добавь в JSON поле route. Доступные маршруты · "+qualityRoutes(phases,target).join(", "));
      add("Обоснование перехода","Composer",returnReason);
    }
    if (scoped && reviewer!=="adversarial") {
      add("Данные Story","JSON","Story:\n"+JSON.stringify(story,null,2),"\n");
      if (reviewer==="architecture_compliance") file("context_pack.md","Enrich");
      if (files.has("verify.json")) add("verify.json","Verify","Verification evidence:\n"+files.get("verify.json"),"\n","verify.json");
    }
    add("Формат ответа","Review",'Return only JSON {"verdict":"pass" or "reject","feedback":"reason"}.',"\n");
  } else {
    const instruction = {
      enrich:spec.step==="knowledge" ? "Отбери только важные для задачи правила и передай в context_pack.md выводы со ссылками." : spec.step==="ocr_research" ? "Сформируй context_pack.md по результатам диагностики и исследования кода."+
        (shared?"":"\n⟨Сводка и вердикт диагностики OCR⟩") : spec.step==="ocr_agent" ? settings.ocr_prompt+"\n⟨Текст, поля и этапы обработки из уведомления⟩" : settings.briefing?"Interview the task owner only about material unresolved issues. Return [] if no clarification is needed.":"Act as Code Researcher.",
      build:classification ? "Inspect the actual diff. Classify changes to DDD Core and contracts. Do not edit files. Return JSON with boolean core_changed and contract_changed." :
        "Implement this story in the worktree using the available plan, tests and feedback. Preserve unrelated work. Do not commit.",
      verify:choosingScope ? "Изучи предыдущие проверки в журнале Story. Обоснуй для каждой команды новый запуск или reuse с attempt_id применимого замера. Выбери тесты и файлы линтера для изменённого поведения Story. Проверь импорты в обе стороны, места вызова и косвенные зависимости по impact.json и коду. Укажи причины и пробелы." : postCode ? "Write runnable tests for the story in this worktree." :
        "Propose the argv of a local foreground check. Return only JSON with argv as a nonempty array. Do not execute the command.",
      test_first:settings.cfg && spec.step!=="tests"?"Design tests for the story. Return a Mermaid flowchart mapping conditional paths to test cases.":"Write runnable tests for the story in this worktree.",
      complete:"Write one Conventional Commits subject line for the accepted work.\nChanged files: ⟨Файлы⟩",
    };
    add("Задание",target,instruction[target]);
    if (scoped) add("Данные Story","JSON",JSON.stringify(story,null,2),"\n");
    if (target==="test_first" && spec.step==="tests") add("test_paths.md","Test-First","Test paths:\n"+files.get("test_paths.md"),"\n","test_paths.md");
    if (target==="build" && !classification && !reviewer && settings.browser_tool) add("Работа с браузером","Build","⟨Инструкция по использованию браузера⟩");
  }
  if (target==="build" && reviewer && settings.browser_tool) add("Работа с браузером","Build","⟨Инструкция по использованию браузера⟩");
  const sourceKB = target==="architect" ? phases.architect : phases.enrich;
  const useKB = (analysis || reviewer || target==="architect" || target==="enrich") && sourceKB.enabled && sourceKB.settings.use_kb && knowledge?.rules?.length;
  if (useKB && (analysis || target==="architect" || reviewer)) {
    add("Уточнение правил","Composer",kbSchema.policy+"\n"+'Используй готовый контекст задачи. Запрашивай через read_knowledge только недостающие правила по ID. ID "*" вернёт список названий с категориями. Если инструмента нет, верни только JSON {"read_knowledge":"id"} для запроса.');
  } else if (useKB && !followup) {
    const rules = knowledge.rules.map(r=>r.id+" · "+kbSchema.categories[r.category].label+" · "+r.title+
      (r.mode==="always"?"\n"+r.text+"\n"+r.sources.join(", "):" · read_knowledge")).join("\n");
    add("Правила проекта","База знаний",kbSchema.policy+"\n\n"+rules+"\nОтбери важные для задачи правила и передай в контекст выводы со ссылками на источники.");
  }
  const writable = !reviewer && !classification && !setup && (target === "build" || postCode || (target === "test_first" && (!settings.cfg || spec.step==="tests")));
  const scratch = reviewer && (["build","test_first"].includes(target) || target==="verify" && settings.post_code && !phases.test_first.enabled);
  const diff = !setup && !command && phases.build.enabled && (["build","verify","review","approve"].includes(target) || target==="test_first" && reviewer);
  const checks = !setup && !command && !classification && (analysis || writable && ["test_first","build"].includes(target) || reviewer && diff) &&
    isEnabled(phases,"verify") && phases.verify.settings.checks.some(x=>["lint","test"].includes(x));
  const ocr = phases.enrich.enabled && phases.enrich.settings.ocr_agent && (independent || causal || analysis || reviewer || routeStep || target==="enrich" && (spec.step==="ocr_agent" || followup));
  const model = (!shared && spec.step==="ocr_agent" && settings.ocr_model) || (reviewer ? owner.gate.reviewer_models[reviewer]||owner.gate.model : owner.model) || demoModels[0].id;
  const usingPi = model.startsWith("pi/");
  const parameters = {...owner.model_options?.[recipient]};
  const journalDisabled = parameters.disabled_tools || [];
  // Ignore the retired output cap in old templates, just like local execution.
  delete parameters.max_tokens;
  if (independent || target==="enrich" && !reviewer && !shared || target==="verify" && !postCode && !setup || reviewAnalysis) parameters.session="fresh";
  if (command) {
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
    if (tool.name === "run_check") return checks;
    return writable || scratch || !["edit","write"].includes(tool.name);
  }).map(tool => {
    if (tool.name !== "read_artifact") return tool;
    const sample = structuredClone(tool);
    sample.parameters.properties.name.enum = [...files.keys()];
    return sample;
  });
  if(checks && !muted.includes("run_check") && !definitions.some(t=>t.name==="run_check"))
    definitions.push({name:"run_check", description:"Отдельный прогон тестов или линтера через Composer",parameters:{type:"object"}});
  if (!command && !independent && target!=="complete") {
    const available=Object.keys(storyTools).filter(name=>!journalDisabled.includes(name) &&
      !(storyReadRequiresArtifact(name) && journalDisabled.includes("read_artifact")));
    for (const name of available) definitions.push({name,description:storyTools[name],parameters:{type:"object"}});
    if(available.length) add("Журнал задачи","Composer",[
      available.some(storyReadRequiresArtifact)
        ? "При возврате изучи историю попыток и замечаний по разным фазам. Если проблема возвращается, заново исследуй причину и проверь альтернативную гипотезу."
        : "Чтение журнала отключено. Используй переданные материалы и укажи недостающие доказательства.",
      reviewer ? "Независимо оцени, устранена ли причина и нужно ли изменить подход."
        : "Реши, сохранять ли подход, с учётом прошлых попыток и исходных критериев приёмки.",
      ...available.map(name=>name+" · "+storyTools[name])
    ].join("\n"));
  }
  if (ocr) {
    for(const name of ["get_processing","get_document","get_trace","get_model_calls","get_validation","get_attempts","find_similar"])
      if(!muted.includes(name) && !(name==="get_model_calls" &&
        ["get_document","get_trace","get_processing"].some(key=>muted.includes(key))))
        definitions.push({name,description:name==="get_model_calls"?"Запрос и ответ модели по номеру вызова":"Чтение OCR в локальном Composer",parameters:{type:"object"}});
  }
  if (writable && ["test_first","build"].includes(target) && phases.enrich.enabled && phases.enrich.settings.ocr_agent &&
      [phases.enrich,owner].every(p=>!p.model_options?.executor?.disabled_tools?.some(name=>
        ["read","get_document","get_trace","get_processing","get_model_calls"].includes(name)))) {
    definitions.push({name:"get_model_calls",description:"Запросы и ответы моделей исходной обработки OCR",parameters:{type:"object"}});
    add("Трассировка OCR","Composer","Только для задачи OCR после Enrich. Вызови get_model_calls без аргументов, затем по номеру call с view=full.");
  }
  if(useKB && !muted.includes("read_knowledge") && (analysis || reviewer || target==="architect" || knowledge.rules.some(r=>r.mode==="topic")) && !owner.input_exclusions?.[recipient]?.includes("rules"))
    definitions.push({name:"read_knowledge",description:"Запись по ID или список названий с категориями по *",parameters:{type:"object"}});
  if((reviewer || analysis) && (ocr || checks || scratch)) add("Инструменты проверки","Composer",
    [ocr && "Сверь выводы с данными исходной обработки через инструменты OCR.", checks && "Используй run_check для независимой проверки.", scratch && "edit и write изменяют только черновик."].filter(Boolean).join(" "));
  const system = (writable || scratch ? piSample.write : piSample.read).split("\n").filter(line =>
    !muted.some(name => line.startsWith("- "+name+":") || line.startsWith("- Use "+name+" "))).join("\n");
  const pi = usingPi ? {system, definitions, thinking:parameters.thinking} : undefined;
  const keys = {"Инструкция роли":"instruction","Задача":"task","Текст задачи":"task","Текущая Story":"story",
    "Данные Story":"story","Правила проекта":"rules","Уточнение правил":"rules","Замечания":"feedback"};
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
  const sameAttempt=classification || (target==="test_first" && spec.step==="tests");
  const explicitContinuation=parameters.session==="continue" && scoped && (has("build") || has("test_first"));
  return {demoWindow:200000,pi,parts:included,assembly:{rows,recipient},excluded:[...files.keys()].filter(name=>!included.some(p=>p.artifact===name)),
    model,parameters,runtime:usingPi ? "pi" : "cli", tools:pi?.definitions.map(t=>t.name),
    resumed:followup || (parameters.session!=="fresh" && !reviewer && (sameAttempt || explicitContinuation))};
}
