import { z } from "zod";

export const projectId = z.uuid();
export const action = z.enum(["start", "resume", "pause", "next", "pause_queue", "resume_queue"]);
export type Action = z.infer<typeof action>;
export const project = z.object({ id: projectId, name: z.string(), factory: z.string() });
export const task = z.object({
  id: z.string(),
  number: z.number(),
  title: z.string(),
  phase: z.string().nullable(),
  status: z.string(),
  story_id: z.string().nullish(),
  stage: z.string().nullish(),
  reviewer: z.string().nullish(),
  check_name: z.string().nullish(),
  decision: z.string().nullish(),
  version: z.number().nullish(),
});
export const board = z.object({
  stamp: z.string(),
  today: z.number(),
  tasks: z.array(task),
  phases: z.array(z.string()),
  status: z.string(),
  accepted: z.number(),
  limit: z.number().nullable(),
  queuePaused: z.boolean(),
  warning: z.boolean(),
  intakeAction: action.nullable(),
  version: z.number().nullable(),
});
export type Board = z.infer<typeof board>;
export type Project = z.infer<typeof project>;

const source = z.object({
  stamp: z.string(),
  today: z.number(),
  tasks: z.array(task),
  runtime: z.object({
    status: z.string(),
    receiving: z.boolean(),
    accepted: z.number(),
    queue_paused: z.union([z.number(), z.boolean()]),
    started_at: z.number().nullable(),
    warning: z.string().nullish(),
    error: z.string().nullish(),
  }),
  options: z.object({
    enabled: z.boolean(),
    notifications: z.boolean(),
    phase_enabled: z.boolean(),
    intake: z.string(),
    batch_size: z.number(),
  }),
  config: z.object({
    phases: z.record(z.string(), z.object({ enabled: z.boolean() })),
    completion: z.object({ auto_commit: z.boolean() }),
  }),
  versions: z.array(z.object({ version: z.number() })),
});

export function snapshot(raw: unknown): Board {
  const { config, options: o, runtime: r, versions, tasks, stamp, today } = source.parse(raw);
  const build = config.phases.build?.enabled;
  const phases = [
    "enrich",
    "architect",
    "plan",
    "test_first",
    "build",
    "verify",
    "review",
    "approve",
  ].filter((id) => config.phases[id]?.enabled && (build || !["approve", "verify"].includes(id)));
  if (o.phase_enabled) phases.unshift("intake");
  if (build && config.completion.auto_commit) phases.push("complete");
  const intakeAction = r.receiving
    ? "pause"
    : !o.phase_enabled || !(o.notifications || o.enabled) || r.status === "working"
      ? null
      : ["filled", "closed"].includes(r.status)
        ? "next"
        : r.started_at === null
          ? "start"
          : "resume";
  return {
    stamp,
    today,
    tasks,
    phases,
    status: r.status,
    accepted: r.accepted,
    limit: o.intake === "single" ? 1 : o.intake === "batch" ? o.batch_size : null,
    queuePaused: !!r.queue_paused,
    warning: !!(r.error || r.warning),
    intakeAction,
    version: versions[0]?.version ?? null,
  };
}

// A server-side client with a fixed set of loopback routes. The phone never gets a Composer token.
export function composer(port: number) {
  const origin = "http://127.0.0.1:" + z.number().int().min(1024).max(65535).parse(port);
  async function get(path: string, command?: Action): Promise<any> {
    const init: RequestInit = { redirect: "error", signal: AbortSignal.timeout(6000) };
    if (command) {
      const session = await get("/session");
      init.method = "POST";
      init.headers = {
        Origin: origin,
        "Content-Type": "application/json",
        "X-WF-Token": z.string().min(1).parse(session.token),
      };
      init.body = JSON.stringify({ action: command });
    }
    const response = await fetch(origin + "/api" + path, init).catch(() => {
      throw new Error(
        "Нет связи с Composer на порту " + port + ". Проверьте запуск на компьютере.",
      );
    });
    if (!response.ok) {
      const data = await response.json().catch(() => null);
      throw new Error(data?.error || "Ошибка Composer " + response.status);
    }
    return response.json();
  }
  async function projects(): Promise<Project[]> {
    const rows = z
      .array(
        z.object({
          id: projectId,
          name: z.string(),
          factory_name: z.string().nullish(),
          factory_enabled: z.boolean().optional(),
        }),
      )
      .parse(await get("/projects"));
    return rows
      .filter((p) => p.factory_enabled)
      .map((p) => ({ id: p.id, name: p.name, factory: p.factory_name || p.name }));
  }
  async function read(id: string, since?: string) {
    const path = "/projects/" + projectId.parse(id) + "/factory-board";
    const data = await get(since ? path + "?since=" + encodeURIComponent(since) : path);
    return data.unchanged ? null : snapshot(data);
  }
  async function control(id: string, cmd: Action, stamp: string) {
    action.parse(cmd);
    const current = await read(id);
    if (
      !current ||
      current.stamp !== stamp ||
      (cmd !== current.intakeAction &&
        cmd !== (current.queuePaused ? "resume_queue" : "pause_queue"))
    ) {
      throw new Error("Состояние фабрики изменилось. Проверьте карту и подтвердите заново.");
    }
    return snapshot(await get("/projects/" + id + "/factory-control", cmd));
  }
  return { projects, read, control };
}
