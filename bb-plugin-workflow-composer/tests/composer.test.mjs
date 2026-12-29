import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { randomUUID } from "node:crypto";
import { composer, snapshot } from "../composer.ts";

const id = randomUUID();
function data() {
  return {
    stamp: "7",
    today: 1,
    versions: [{ version: 3 }],
    options: {
      enabled: false,
      notifications: true,
      phase_enabled: true,
      intake: "batch",
      batch_size: 4,
      instructions: "private",
    },
    config: {
      phases: Object.fromEntries(
        ["plan", "verify", "review", "approve"].map((key) => [key, { enabled: true }]),
      ),
      completion: { auto_commit: true },
    },
    runtime: { status: "idle", queue_paused: 0, receiving: false, accepted: 0, started_at: null },
    tasks: [
      {
        id: randomUUID(),
        number: 4,
        title: "Sample",
        phase: "plan",
        status: "running",
        question: "private",
      },
    ],
    other: [{ prompt: "private" }],
  };
}

test("only effective phases and mobile fields are returned", () => {
  const raw = data();
  const view = snapshot(raw);
  assert.deepEqual(view.phases, ["intake", "plan", "review"]);
  assert.equal(view.version, 3);
  assert.equal(view.limit, 4);
  assert.equal(JSON.stringify(view).includes("private"), false);
  raw.config.phases.build = { enabled: true };
  assert.deepEqual(snapshot(raw).phases, [
    "intake",
    "plan",
    "build",
    "verify",
    "review",
    "approve",
    "complete",
  ]);
});

test("intake actions follow runtime independently of queue", () => {
  const raw = data();
  for (const [status, receiving, started_at, expected] of [
    ["idle", false, null, "start"],
    ["working", false, 10, null],
    ["full", true, 10, "pause"],
    ["paused", false, 10, "resume"],
    ["closed", false, 10, "next"],
    ["filled", false, 10, "next"],
  ]) {
    Object.assign(raw.runtime, { status, receiving, started_at, queue_paused: 1 });
    assert.equal(snapshot(raw).intakeAction, expected);
    assert.equal(snapshot(raw).queuePaused, true);
  }
  raw.options.notifications = false;
  assert.equal(snapshot(raw).intakeAction, null);
});

test("reads only configured factories, skips unchanged boards and rejects stale or invalid commands", async (t) => {
  const raw = data(),
    writes = [];
  const server = createServer(async (req, res) => {
    res.setHeader("content-type", "application/json");
    const reply = (obj) => res.end(JSON.stringify(obj));
    if (req.url === "/api/projects")
      return reply([
        { id, name: "Demo", factory_enabled: true, path: "private" },
        { id: randomUUID(), name: "Other" },
      ]);
    if (req.url === "/api/session") return reply({ token: "local-test" });
    if (req.url === "/api/projects/" + id + "/factory-board?since=7")
      return reply({ unchanged: true });
    if (req.url === "/api/projects/" + id + "/factory-board") return reply(raw);
    if (req.url === "/api/projects/" + id + "/factory-control" && req.method === "POST") {
      let body = "";
      for await (const chunk of req) body += chunk;
      writes.push({
        origin: req.headers.origin,
        token: req.headers["x-wf-token"],
        body: JSON.parse(body),
      });
      raw.runtime.queue_paused = 1;
      raw.stamp = "8";
      return reply(raw);
    }
    res.writeHead(404);
    res.end();
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => server.close());
  const port = server.address().port;
  const client = composer(port);
  assert.deepEqual(await client.projects(), [{ id, name: "Demo", factory: "Demo" }]);
  assert.equal(await client.read(id, "7"), null);
  await assert.rejects(client.read("../session"));
  await assert.rejects(client.control(id, "restart_base", "7"));
  await assert.rejects(client.control(id, "start", "6"), /изменилось/);
  await assert.rejects(client.control(id, "resume_queue", "7"), /изменилось/);
  assert.equal((await client.control(id, "pause_queue", "7")).queuePaused, true);
  assert.deepEqual(writes, [
    { origin: "http://127.0.0.1:" + port, token: "local-test", body: { action: "pause_queue" } },
  ]);
});
