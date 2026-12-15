// Plan a transition without running tools. The server composes its model input.
export const phaseNames = {enrich:"Enrich", architect:"Architect", plan:"Plan", test_first:"Test-First",
  build:"Build", verify:"Verify", review:"Review", approve:"Approve", complete:"Commit", report:"Отчёт"};
export const roleNames = {executor:"Исполнитель", judge:"Судья", correctness:"Correctness", security:"Security",
  test_completeness:"Test Completeness", architecture_compliance:"Architecture Compliance", adversarial:"Adversarial"};
export const requiresBuild = new Set(["verify","approve"]);
export const isEnabled = (phases, id) => phases[id].enabled && (!requiresBuild.has(id) || phases.build.enabled);
const usesAgents = gate => ["agent","hybrid"].includes(gate.mode);

export function planTransition(config, source, options, stories) {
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
  const commands = source === "verify" && !(settings.post_code && !phases.test_first.enabled);
  const hasExecutor = source !== "approve" && (source !== "review" || roles.length) &&
    (source !== "enrich" || settings.briefing || settings.code_research) &&
    (!commands || settings.checks.some(c=>c!=="sast"));
  if (hasExecutor) scenarios.push(["incoming",commands ? "Подбор команды" : source === "review" ? "Ревью" : "Исполнитель"]);
  if (source === "test_first" && settings.cfg) {
    scenarios[0][1] = "Построение графа";
    scenarios.push(["tests","Написание тестов"]);
  }
  if (hasExecutor && gate.mode !== "off" && gate.max_retries) scenarios.push(["reject","После отклонения"]);
  if (source === "build") {
    if (settings.max_corrections && phases.verify.enabled && phases.verify.settings.checks.length) scenarios.push(["defect","После ошибки Verify"]);
    if (settings.max_corrections && phases.review.enabled) scenarios.push(["review-defect","После замечаний Review"]);
    if (phases.approve.enabled) scenarios.push(["rework","После приёмки · доработка"]);
  }
  if (usesAgents(gate)) scenarios.push(["gate",source === "approve" ? "Рекомендация" : "Проверка результата"]);
  if (!scenarios.length) return {...result,message:source === "approve" ? "Приёмка вручную. Запрос к модели не требуется." :
    source === "verify" ? "Локальные проверки без запроса к модели." : "В этой фазе нет активных вызовов модели."};
  result.scenario = scenarios.some(([id])=>id===options.scenario) ? options.scenario : scenarios[0][0];
  result.selection = result.scenario;
  result.gate = result.scenario === "gate";
  if (result.scenario === "tests") { result.step = "tests"; result.scenario = "incoming"; }
  if (result.scenario === "defect") result.from = "verify";
  if (result.scenario === "review-defect") { result.from = "review"; result.scenario = "defect"; }
  if (result.scenario === "rework") result.from = "approve";
  result.reviewers = result.gate ? (gate.reviewers.length ? gate.reviewers : ["judge"]) : roles;
  result.reviewer = result.reviewers.includes(options.reviewer) ? options.reviewer : result.reviewers[0];
  return result;
}
