import { activeStep, preparingEnvironment } from "./run-markers.js";
import { environmentTitle } from "./transition-plan.js";

// Slot numbers are internal mesh identifiers, independent of display order.
const machines = {
  monitoring: { notifications: 0, schedule: 1, rules: 2, formation: 3, intake_action: 4 },
  enrich: {
    ocr_agent: 0,
    "reviewer:judge": 1,
    use_kb: 2,
    code_research: 3,
    enrichment: 4,
    cause_analysis: 5,
    briefing: 6,
    route: 7,
    use_glossary: 8,
    independent: 9,
  },
  architect: { design: 0, mermaid: 1, "reviewer:judge": 2 },
  plan: { engine: 0, "reviewer:judge": 1, decomposition_mode: 3 },
  test_first: { cfg: 0, environment_setup: 1, tests: 2 },
  build: { implementation: 0, classification: 1, "reviewer:judge": 2 },
  verify: { update_map: 0, verify_scope: 1, "check:lint": 2, "check:test": 3, "check:coverage": 4, verify_analysis: 5, incident_replay: 6 },
  review: {},
  approve: { human: 0, condition: 2 },
  commit: { commit: 0 },
};
const kinds = Object.keys(machines);
const reviewPairs = [
  "role:correctness",
  "role:security",
  "role:test_completeness",
  "role:architecture_compliance",
  "adversarial",
  "verdict",
  "clean_runs_required",
];

// Read explicit progress only. An unknown step may light the platform but never a guessed machine.
function currentKey(id, progress, decision) {
  const { stage, reviewer } = progress;
  if (preparingEnvironment(stage, decision?.kind)) return "environment_setup";
  if (id === "commit") return "commit";
  if (id === "enrich" && ["route_gate", "gate", "ocr_gate"].includes(stage) && !decision?.kind) return "reviewer:judge";
  if (id === "enrich" && stage === "independent") return "independent";
  if (id === "architect" && stage === "mermaid") return "mermaid";
  if (["gate", "ocr_gate"].includes(stage) && reviewer && !decision?.kind) return "reviewer:" + reviewer;
  if (!stage && !progress.output && !progress.check && !decision?.kind) return null;
  return activeStep(id, progress, decision);
}

export function factoryStations(lanes, config, run, tasks) {
  const setup =
    lanes.some((lane) => lane.id === "verify") && config.phases.verify.settings.checks.length
      ? lanes.find(({ id }) => ["test_first", "build", "verify"].includes(id))?.id
      : null;
  const work = tasks
    .filter((t) => t.run_id && ["running", "waiting"].includes(t.status))
    .map((t) => ({
      runId: t.run_id,
      phase: t.phase,
      status: t.status,
      progress: { stage: t.stage, reviewer: t.reviewer, check: t.check_name },
      decision: { kind: t.decision },
      number: t.number,
    }));
  if (run && ["running", "waiting"].includes(run.status))
    work.push({
      runId: run.run_id,
      phase: run.phase,
      status: run.status,
      progress: run.map_progress || {},
      decision: run.decision,
    });
  return lanes.map(({ id, title, steps }) => {
    const settings = config.phases[id]?.settings;
    const calls = work
      .filter((t) => (t.phase === "complete" ? "commit" : t.phase) === id)
      .map((t) => ({ ...t, key: currentKey(id, t.progress, t.decision) }));
    const rows = [];
    const append = (key, label, detail = "", running = false) => {
      const here = calls.filter((t) => t.key === key);
      rows.push({
        key,
        label,
        detail,
        running: running || here.some((t) => t.status === "running"),
        waiting: here.some((t) => t.status === "waiting"),
      });
    };
    if (id === setup || calls.some((t) => t.key === "environment_setup"))
      append("environment_setup", environmentTitle);
    for (const step of steps) {
      const { key, label, detail } = step;
      if (id === "enrich" && key.startsWith("reviewer:")) {
        if (!rows.some((r) => r.key === "reviewer:judge")) append("reviewer:judge", "Судья");
        continue;
      }
      append(key, label, detail, step.running);
      if (id === "enrich" && key === "cause_analysis" && settings.cause_analysis === "independent")
        append("independent", "Независимый разбор");
    }
    if (id === "enrich") {
      const routed = rows.some((r) => r.key === "route");
      let judge = rows.find((r) => r.key === "reviewer:judge");
      if (!judge && routed) {
        append("reviewer:judge", "Судья");
        judge = rows.at(-1);
      }
      if (judge) {
        const checks = [];
        const reviewers = steps.filter((s) => s.key.startsWith("reviewer:"));
        if (reviewers.length) {
          if (settings.ocr_agent) checks.push("диагноз");
          checks.push("контекст");
        }
        if (routed) checks.push("маршрут");
        judge.detail = "Общая установка проверяет " + checks.join(", ") + ".";
        if (reviewers.length) judge.detail += " Роли · " + reviewers.map((s) => s.label).join(", ");
        const active = calls
          .filter((t) => t.key === judge.key && t.status === "running")
          .map((t) => ({ ocr_gate: "Проверка диагноза", route_gate: "Проверка маршрута", gate: "Проверка контекста" })[t.progress.stage])
          .filter(Boolean);
        if (active.length) judge.activity = [...new Set(active)].join(" · ");
      }
    }
    let next = 10,
      pair = reviewPairs.length;
    for (const row of rows) {
      if (id === "review") {
        let n = reviewPairs.indexOf(row.key);
        if (n === -1) n = pair++;
        // Four lines per transformer. Additional configured checks get another transformer.
        row.slots = [n % 4, n < 8 ? 4 + Math.floor(n / 4) : 10 + Math.floor((n - 8) / 4)];
      } else row.slots = [machines[id][row.key] ?? next++];
    }
    const activeRuns = calls
      .filter((t) => t.status === "running")
      .map((t) => t.runId)
      .filter(Boolean);
    return {
      id,
      title,
      kind: kinds.indexOf(id),
      rows,
      activeRuns,
      running: rows.some((r) => r.running) || calls.some((t) => t.status === "running"),
      waiting: calls.some((t) => t.status === "waiting"),
      tasks: calls.map((t) => t.number).filter(Boolean),
    };
  });
}
