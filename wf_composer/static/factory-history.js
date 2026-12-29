// Compatibility with a running local Composer that serves updated static
// files but has not yet loaded the board's weekly aggregate.
function localDay(date) {
  return [date.getFullYear(), date.getMonth() + 1, date.getDate()].map((n) => String(n).padStart(2, "0")).join("-");
}

// Composer records microseconds. SQLite rounds each timestamp to the
// nearest millisecond in julianday(), while Date.parse truncates it.
function timestamp(iso) {
  return Date.parse(iso) + (/\.\d{3}[5-9]/.test(iso) ? 1 : 0);
}

// Older servers expose actor and round in the quality timeline, and gate
// verdicts in the version history. A rejected proposal alone is not a return.
async function legacyReturns(api, run) {
  const applied = new Set();
  let rejected, diagnosis, research, count = 0;
  for (const e of run.events) {
    if (e.kind === "phase_rejected") rejected = e.attempt_id;
    if (e.kind === "phase_completed") rejected = null;
    if (e.kind === "transition" && rejected) {
      applied.add(rejected);
      rejected = null;
    }
    if (e.kind === "ocr_review") diagnosis = e.actor === "judge" && e.verdict === "reject";
    if (e.kind === "ocr_diagnosis" && diagnosis) {
      count++;
      diagnosis = false;
    }
    if (e.kind === "route_checked") research = e.actor === "judge" && e.route_decision === "investigate";
    if (e.kind === "decision" && e.action === "investigate") research = false;
    if (e.kind === "route_proposed" && research) {
      count++;
      research = false;
    }
  }
  if (applied.size) {
    const versions = await api("/runs/" + encodeURIComponent(run.run_id) + "/versions");
    for (const v of versions) {
      if (applied.has(v.attempt) && v.reviews?.some((r) =>
        r.reviewer === "judge" && r.verdict === "reject" && (!r.stage || r.stage === "gate"))) {
        count++;
        applied.delete(v.attempt);
      }
    }
  }
  return count;
}

async function archiveWeek(api, base, today, current, returnCache, publish) {
  const days = new Map();
  for (let i = 6; i >= 0; i--) {
    const d = new Date(today);
    d.setDate(d.getDate() - i);
    const date = localDay(d);
    days.set(date, { date, done: 0, stopped: 0, cancelled: 0, committed: 0, integrated: 0, durations: [], decisions: {}, judge_returns: [] });
  }
  const first = days.keys().next().value;
  const runs = new Map();
  const seen = new Set(),
    pending = new Map();
  // Archive pages are selected by most recent change, but each page is
  // returned in task number order. Always finish the boundary page.
  let offset = 0;
  while (current()) {
    const page = await api(base + "/factory-board?offset=" + offset);
    let earlier = false;
    for (const t of page.tasks) {
      if (seen.has(t.id)) continue;
      seen.add(t.id);
      const date = localDay(new Date(t.updated_at ? timestamp(t.updated_at) : t.started * 1000));
      if (date < first) earlier = true;
      const day = days.get(date);
      if (!day || !["done", "stopped", "cancelled"].includes(t.status)) continue;
      day[t.status]++;
      if (t.status !== "done") continue;
      if (t.commit_sha) {
        day.committed++;
        if (t.integrated) day.integrated++;
      }
      if (t.run_id) pending.set(t.run_id, { day, task: t });
      else day.decisions.unknown = (day.decisions.unknown || 0) + 1;
    }
    if (!page.more || earlier || !page.tasks.length) break;
    offset += page.tasks.length;
  }
  // Match exact runs. The journal includes earlier attempts that no longer
  // represent the outcome of the task.
  offset = 0;
  while (pending.size && current()) {
    const page = await api(base + "/factory-journal?view=quality&status=done&offset=" + offset);
    for (const row of page.rows) {
      const match = pending.get(row.run_id);
      if (!match) continue;
      const { day, task } = match;
      pending.delete(row.run_id);
      const kind = task.commit_sha ? "changed" :
        row.outcome === "close_case" && row.route === "already_fixed" ? "already_fixed" : row.outcome || "unknown";
      day.decisions[kind] = (day.decisions[kind] || 0) + 1;
      runs.set(row.run_id, { day, key: row.run_id + "/" + row.updated_at });
      const elapsed = timestamp(row.updated_at) - timestamp(row.created_at);
      if (Number.isFinite(elapsed) && elapsed >= 0) day.durations.push(elapsed / 1000);
    }
    if (!(page.next_offset > offset)) break;
    offset = page.next_offset;
  }
  for (const { day, task } of pending.values()) {
    const kind = task.commit_sha ? "changed" : "unknown";
    day.decisions[kind] = (day.decisions[kind] || 0) + 1;
  }
  const week = [...days.values()].map(({ durations, ...day }) => {
    durations.sort((a, b) => a - b);
    const n = durations.length;
    return {
      ...day,
      timed: n,
      median: n ? (durations[Math.floor((n - 1) / 2)] + durations[Math.floor(n / 2)]) / 2 : null,
      p90: n ? durations[Math.ceil(n * 0.9) - 1] : null,
    };
  });
  // Keep the dashboard usable while loading the two-run comparison pages.
  if (current()) publish(week);
  const missing = [...runs.keys()].filter((id) => !returnCache.has(runs.get(id).key));
  for (let i = 0; i < missing.length && current(); i += 2) {
    const ids = missing.slice(i, i + 2).map(encodeURIComponent);
    const data = await api(base + "/factory-journal?view=quality&compare=" + ids.join(","));
    for (const run of data.compare ?? []) {
      if (!current()) return;
      if (runs.has(run.run_id)) returnCache.set(runs.get(run.run_id).key, await legacyReturns(api, run));
    }
  }
  for (const { day, key } of runs.values()) {
    if (returnCache.has(key)) day.judge_returns.push(returnCache.get(key));
  }
  return week;
}

export function boardHistory(api, base, refresh, closed) {
  let cache;
  const returnCache = new Map();
  return (board) => {
    if (board.outcomes?.[0]?.decisions) return board;
    const today = new Date();
    const key = JSON.stringify([
      localDay(today),
      board.tasks
        .filter((t) => ["done", "stopped", "cancelled"].includes(t.status))
        .map((t) => [t.id, t.run_id, t.status, t.updated_at, t.commit_sha, t.integrated]),
    ]);
    if (cache?.key !== key) {
      const entry = (cache = { key, loading: true });
      const current = () => entry === cache && !closed();
      archiveWeek(api, base, today, current, returnCache, (days) => {
        entry.days = days;
        refresh();
      }).then(
        (days) => {
          if (!current()) return;
          entry.days = days;
          entry.loading = false;
          refresh();
        },
        () => {
          if (!current()) return;
          entry.loading = false;
          entry.retry = () => {
            cache = null;
            refresh();
          };
          refresh();
        },
      );
    }
    return { ...board, outcomes: cache.days ?? board.outcomes, historyLoading: cache.loading, retryHistory: cache.retry };
  };
}
