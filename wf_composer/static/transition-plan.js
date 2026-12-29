// Plan a transition without running tools. The server composes its model input.
export const phaseNames = {enrich:"Enrich", architect:"Architect", plan:"Plan", test_first:"Test-First",
  build:"Build", verify:"Verify", review:"Review", approve:"Approve", complete:"Commit", report:"Отчёт"};
const qualityRouteNames = {review:"Передать в Review", approve:"Дальше", build:"Вернуть в Build", enrich:"Вернуть в Enrich",
  architect:"Вернуть в Architect", plan:"Вернуть в Plan",
  test_first:"Вернуть в Test-First", verify:"Повторить Verify",
  human:"Передать человеку"};
export const qualityRouteLabel = ({route,review_enabled}) => route==="review" && review_enabled===false ?
  "Дальше" : route==="environment" ? "Восстановить окружение" : qualityRouteNames[route] || route;
export const qualityRoutes = (phases,source) => Object.keys(qualityRouteNames).filter(key=>{
  if (key==="approve" || key==="review") return key===(source==="review" ? "approve" : "review");
  return key==="human" || phases[key].enabled;
});
export const roleNames = {executor:"Исполнитель", judge:"Судья", correctness:"Корректность", security:"Безопасность",
  test_completeness:"Полнота тестов", architecture_compliance:"Соответствие архитектуре", adversarial:"Арбитр"};
export const requiresBuild = new Set(["verify","approve"]);
export const isEnabled = (phases, id) => phases[id].enabled && (!requiresBuild.has(id) || phases.build.enabled);
export const environmentTitle = "Подготовка окружения";
export function environmentPhase(phases) {
  if (!phases.verify?.settings.checks?.length || !isEnabled(phases,"verify")) return;
  return ["test_first","build","verify"].find(id=>isEnabled(phases,id));
}
const usesAgents = gate => ["agent","hybrid"].includes(gate.mode);

export function planTransition(config, source, options, stories, routing=false) {
  const phases = config.phases, {settings,gate} = phases[source];
  const scoped = source === "test_first" || (phases.build.enabled && ["build","verify","review"].includes(source));
  const notes = [], scenarios = [];
  const result = {target:source,scenarios,notes,showStory:scoped,story:scoped && (stories.find(s=>s.id===options.storyId) || stories[0])};
  if (!isEnabled(phases,source)) return {...result,message:"Включите фазу, чтобы настроить её запрос."};
  let roles = [];
  if (source === "review") {
    roles = [...settings.roles];
    if (roles.length && settings.adversarial) roles.push("adversarial");
  }
  const hasExecutor = source !== "approve" && (source !== "review" || roles.length) &&
    (source !== "enrich" || settings.briefing || settings.code_research);
  if (source==="enrich" && settings.cause_analysis==="independent")
    scenarios.push(["independent","Независимый разбор"]);
  if (source==="enrich" && settings.ocr_agent) {
    scenarios.push(["ocr_agent","Диагностика"]);
    if (usesAgents(gate)) scenarios.push(["ocr_gate","Проверка диагноза"]);
    if (settings.code_research) scenarios.push(["ocr_research","Исследование после OCR"]);
  }
  if (source==="verify") {
    if (settings.update_map) scenarios.push(["update_map","Обновление карты ветвлений"]);
    if (settings.post_code && !phases.test_first.enabled) scenarios.push(["tests","Написание тестов"]);
    if (settings.checks.length) scenarios.push(["verify_scope","Охват проверок"]);
    if (settings.checks.some(c=>c!=="sast")) scenarios.push(["command","Подбор команды"]);
    if (settings.incident_replay) scenarios.push(["incident_replay","Воспроизведение инцидента"]);
  }
  if (hasExecutor) scenarios.push(["incoming",source === "verify" ? "Анализ результатов" : source === "review" ? "Ревью" : "Исполнитель"]);
  if (source==="enrich" && settings.cause_analysis && settings.cause_analysis!=="off")
    scenarios.push(["cause_analysis","Анализ первопричины"]);
  if (source==="verify" && settings.update_map && phases.review.enabled)
    scenarios.push(["map-review","Карта после замечаний Review"]);
  if (source==="review" && scoped) scenarios.push(["review_analysis","Анализ заключений"]);
  if (source==="enrich" && settings.use_kb && !settings.code_research)
    scenarios.push(["knowledge","Отбор правил"]);
  if (source === "test_first" && settings.cfg) {
    scenarios[0][1] = "Карта ветвлений";
    scenarios.push(["tests","Написание тестов"]);
  }
  if (source===environmentPhase(phases)) scenarios.push(["environment_setup",environmentTitle]);
  if (hasExecutor && gate.mode !== "off" && gate.max_retries) scenarios.push(["reject","После отклонения"]);
  if (source === "build") {
    scenarios.push(["classification","Классификация изменений"]);
    if (settings.max_corrections && phases.verify.enabled) scenarios.push(["defect","После возврата из Verify"]);
    if (settings.max_corrections && phases.review.enabled) scenarios.push(["review-defect","После замечаний Review"]);
    if (phases.approve.enabled) scenarios.push(["rework","После приёмки · доработка"]);
  }
  if (usesAgents(gate)) scenarios.push(["gate",source === "approve" ? "Рекомендация" :
    source==="enrich" && settings.ocr_agent ? "Проверка контекста" : "Проверка результата"]);
  if(source==="enrich" && routing) scenarios.push(["route","Выбор маршрута"],["route_gate","Проверка маршрута"]);
  if (!scenarios.length) return {...result,message:source === "approve" ? "Приёмка вручную. Запрос к модели не требуется." :
    "В этой фазе нет активных вызовов модели."};
  const selected = options.scenario || "incoming";
  result.scenario = scenarios.some(([id])=>id===selected) ? selected : scenarios[0][0];
  result.selection = result.scenario;
  if (["ocr_gate","route_gate"].includes(result.scenario)) { result.step = result.scenario; result.scenario = "gate"; }
  result.gate = result.scenario === "gate";
  if (["route","independent","cause_analysis","ocr_agent","ocr_research","knowledge","classification","tests","command","update_map","verify_scope","incident_replay","review_analysis","environment_setup"].includes(result.scenario)) {
    result.step = result.scenario;
    result.scenario = "incoming";
  }
  if (result.scenario === "defect") result.from = "verify";
  if (result.scenario === "map-review") { result.from = "review"; result.scenario = "defect"; result.step = "update_map"; }
  if (result.step==="environment_setup" && phases[source].model_options?.executor?.session!=="fresh")
    notes.push("Если подготовка потребует вызова модели, исполнитель продолжит эту сессию на следующем этапе фазы.");
  if (result.scenario === "review-defect") { result.from = "review"; result.scenario = "defect"; }
  if (result.scenario === "rework") result.from = "approve";
  result.reviewers = result.step==="review_analysis" ? [] : result.step==="route_gate" ? ["judge"] :
    result.gate ? (gate.reviewers.length ? gate.reviewers : ["judge"]) : roles;
  result.reviewer = result.reviewers.includes(options.reviewer) ? options.reviewer : result.reviewers[0];
  return result;
}
