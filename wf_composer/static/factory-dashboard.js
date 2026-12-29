import { icon } from "./shell.js";

// The board supplies a live queue and calendar totals. A task supplies only
// its own events. Never treat the most recent page of tasks as the archive.
function item(tag, text, cls) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (cls) el.className = cls;
  if (tag === "button") el.type = "button";
  return el;
}
function panel(name, badge, tone = "") {
  const box = item("div", null, "df-panel");
  const head = item("div", null, "df-caption");
  head.append(item("strong", name), item("small", badge, tone));
  box.append(head);
  return box;
}
function reading(box, label, value, tone = "") {
  const row = item("div", null, "df-reading " + tone);
  row.append(item("span", label), item("b", value ?? "—"));
  box.append(row);
}
function meter(box, label, value, limit, tone) {
  reading(box, label, limit == null ? value : (value ?? "—") + " / " + limit, tone);
  const rail = item("div", null, "df-meter " + tone);
  const bar = item("div");
  bar.style.width = (limit && value != null ? Math.min(value / limit, 1) * 100 : 0) + "%";
  rail.append(bar);
  box.append(rail);
}
const intakeNames = {
  working: "В работе",
  open: "Открыт",
  paused: "На паузе",
  off: "Выключен",
  idle: "Не запущен",
  closed: "Закрыт",
  filled: "Партия набрана",
  full: "Очередь полна",
  error: "Ошибка",
};
function statusTone(status) {
  if (status === "error" || status === "failed") return "red";
  if (status === "waiting") return "gold";
  if (["off", "paused", "full", "stopped", "cancelled"].includes(status)) return "neutral";
  return "";
}
function capacity(board, tasks) {
  const { options: o, runtime: r } = board;
  const box = panel("Приём задач", "");
  box.title = "Intake · " + (intakeNames[r.status] ?? "—");
  const waiting = tasks.filter((t) => !t.run_id && ["queued", "created"].includes(t.status)).length;
  meter(box, "Очередь / лимит", waiting, o.queue_limit, "neutral");
  meter(box, "Свободно мест", r.available, o.sequence ? 1 : o.parallel, "");
  reading(box, "Принято с запуска", r.accepted);
  return box;
}
function outcomes(days) {
  const box = panel("Задачи по дням", "7 дней");
  const done = days.reduce((a, d) => a + d.done, 0);
  const halted = (d) => d.stopped + d.cancelled;
  const other = days.reduce((a, d) => a + halted(d), 0);
  const peak = Math.max(1, ...days.map((d) => d.done + halted(d)));
  const plot = item("div", null, "df-plot");
  for (const d of days) {
    const col = item("div", null, "df-day");
    const date = d.date.split("-").reverse().join(".");
    col.title = date + " · Готово " + d.done + " · Остановлено " + d.stopped + " · Отменено " + d.cancelled;
    col.setAttribute("aria-label", col.title);
    col.setAttribute("role", "img");
    const stack = item("div", null, "df-stack");
    for (const [count, tone] of [
      [d.done, ""],
      [halted(d), "neutral"],
    ]) {
      const bar = item("i", null, tone);
      bar.style.height = (count / peak) * 100 + "%";
      stack.append(bar);
    }
    col.append(stack, item("small", date.slice(0, 5)));
    plot.append(col);
  }
  const legend = item("div", null, "df-legend");
  legend.append(item("span", "Готово " + done), item("span", "Остановлено и отменено " + other, "neutral"));
  box.title = "Текущий итог каждой задачи по дате обновления запуска · местное время сервера";
  box.append(plot, legend);
  return box;
}
function attention(tasks, stations, openTask, version) {
  const issues = tasks
    .filter((t) => ["waiting", "failed"].includes(t.status))
    .sort((a, b) => (a.updated_at ?? "").localeCompare(b.updated_at ?? ""));
  const box = panel("Требуют внимания", issues.length, issues.some((t) => t.status === "failed") ? "red" : issues.length ? "gold" : "neutral");
  if (!issues.length) {
    box.append(item("p", "Нет задач, ожидающих решения или повторного запуска."));
    return box;
  }
  const list = item("div", null, "df-scroll");
  for (const t of issues) {
    const btn = item("button", null, "df-issue");
    const phase = stations.find((s) => s.id === t.phase)?.title ?? t.phase ?? "Intake";
    const tag = t.version && t.version !== version ? " · v" + t.version : "";
    btn.append(
      item("b", "#" + t.number + " · " + phase + tag, statusTone(t.status)),
      item("span", t.question || t.error || t.title),
    );
    const action = t.status === "waiting" ? "К решению" : "Открыть задачу";
    btn.setAttribute("aria-label", [action, "#"+t.number, phase, t.question || t.error || t.title].join(" · "));
    btn.title = [action, t.title, t.question, t.error].filter(Boolean).join("\n");
    btn.onclick = () => openTask(t);
    list.append(btn);
  }
  box.append(list);
  return box;
}
function phases(stations, inspect, events) {
  const live = !events && stations.some((s) => s.tasks.length);
  const counts = stations.map((s) =>
    events
      ? events.filter((e) => e.kind === "phase_started" && e.phase === s.id).length
      : live
        ? s.tasks.length
        : s.rows.length,
  );
  const box = panel(
    events ? "Запуски фаз" : live ? "Задачи по фазам" : "Этапы по фазам",
    counts.reduce((a, b) => a + b, 0),
  );
  const list = item("div", null, "df-scroll");
  const peak = Math.max(1, ...counts);
  stations.forEach((s, i) => {
    const row = item("button", null, "df-phase" + (s.running ? " active" : s.waiting ? " gold" : ""));
    const bar = item("i");
    bar.style.width = (counts[i] / peak) * 100 + "%";
    const track = item("span", null, "df-track");
    track.append(bar);
    row.append(item("span", s.title), track, item("b", counts[i]));
    const work = s.rows.filter((r) => r.running || r.waiting).map((r) => r.activity || r.label);
    row.title = [s.title, ...work, ...s.tasks.map((n) => "#" + n)].join(" · ");
    row.onclick = () => inspect(i);
    list.append(row);
  });
  box.append(list);
  return box;
}
function taskPanels(stations, run, events, returns) {
  const title = (id) => stations.find((s) => s.id === id)?.title ?? id;
  const current = panel("Текущая фаза", title(run.phase), statusTone(run.status));
  const active = stations.flatMap((s) => s.rows.filter((r) => r.running || r.waiting));
  const states = {
    running: "В работе",
    waiting: "Ждёт решения",
    done: "Готово",
    stopped: "Остановлен",
    failed: "Ошибка",
    cancelled: "Отменён",
  };
  reading(current, "Статус", states[run.status] ?? run.status, statusTone(run.status));
  if (run.story_id) reading(current, "Story", run.story_id);
  if (active.length) current.append(item("div", active.map((r) => r.activity || r.label).join(" · "), "df-activity"));
  const stats = panel("События запуска", "");
  for (const [label, kind, tone] of [
    ["Вызовы агентов", "call_started", "blue"],
    ["Сбои вызовов", "call_failed", "red"],
    ["Решения", "decision", ""],
  ]) {
    reading(stats, label, events.filter((e) => e.kind === kind).length, tone);
  }
  const history = panel("Возвраты между фазами", returns.length, returns.length ? "gold" : "neutral");
  if (!returns.length) history.append(item("p", "В этом запуске нет подтверждённых возвратов."));
  const list = item("div", null, "df-scroll");
  for (const event of returns.slice().reverse()) {
    const line = item("div", title(event.from) + " → " + title(event.to), "df-return");
    if (event.story && !event.taskOnly) line.append(item("small", " · " + event.story));
    line.title = event.reason ?? "";
    list.append(line);
  }
  history.append(list);
  return [current, stats, history];
}
function judgeMetrics(board) {
  const values = (board.outcomes ?? []).flatMap((day) => day.judge_returns ?? []).sort((a, b) => a - b);
  const n = values.length;
  const total = (board.outcomes ?? []).reduce((sum, day) => sum + day.done, 0);
  const median = n ? (values[Math.floor((n - 1) / 2)] + values[Math.floor(n / 2)]) / 2 : null;
  const help = board.historyLoading ? "Загрузка истории…" : board.retryHistory ? "История недоступна" :
    "Возвраты судьями на доработку за 7 дней. Последний запуск завершённых задач, включая задачи без возвратов. " +
    "Данные по " + n + " из " + total + " задач.";
  const value = (v) => board.historyLoading ? "…" : v == null ? "—" : v.toLocaleString("ru-RU");
  return [
    ["С возвратами · 7 дней", n && !board.historyLoading ? values.filter((x) => x > 0).length + " из " + n : value(null), "gold df-corrections", help],
    ["Судьи · медиана возвратов", value(median), "gold df-corrections", help],
    ["Судьи · макс. возвратов", value(values.at(-1)), "gold df-corrections", help],
  ];
}
function hudMetrics(root, stations, { board, tasks, run, events, returns }) {
  const count = (status) => tasks.filter((t) => t.status === status).length;
  const calls = (kind) => events.filter((e) => e.kind === kind).length;
  const stages = stations.reduce((sum, s) => sum + s.rows.length, 0);
  const keys = board
    ? [
        ["activity", "В работе", count("running"), "", "running"],
        ["layers", "Очередь", count("queued"), "", "queued"],
        ["clock-3", "Ждут решения", count("waiting"), "gold", "waiting"],
        ["circle-dashed", "Ошибки", count("failed"), "red"],
        ["circle-check-big", "Готово сегодня", board.today, "", "done"],
      ]
    : run
      ? [
          ["workflow", "Старты фаз", calls("phase_started")],
          ["activity", "Вызовы", calls("call_started")],
          ["shield-check", "Решения", calls("decision")],
          ["git-branch", "Возвраты", returns.length, "gold"],
          ["circle-dashed", "Сбои", calls("call_failed"), "red"],
        ]
      : [
          ["workflow", "Фазы", stations.length],
          ["layers", "Этапы", stages],
          [
            "shield-check",
            "Судьи",
            stations.flatMap((s) => s.rows).filter((r) => r.key.startsWith("reviewer:")).length,
          ],
          [
            "flask-conical",
            "Проверки",
            stations.flatMap((s) => s.rows).filter((r) => r.key.startsWith("check:")).length,
          ],
        ];
  const working = stations.filter((s) => s.running);
  const route = stations.map((s) => s.title);
  const summary = board
    ? [
        ["Intake", intakeNames[board.runtime.status] ?? "—", statusTone(board.runtime.status)],
        ...judgeMetrics(board),
      ]
    : run
      ? [
          ["Фаза", stations.find((s) => s.id === run.phase)?.title ?? run.phase, statusTone(run.status)],
          [
            "Этап",
            working.flatMap((s) => s.rows.filter((r) => r.running).map((r) => r.activity || r.label)).join(", ") || "—",
          ],
          ["Story", run.story_id ?? "—"],
          ["Завершения фаз", calls("phase_completed")],
        ]
      : [
          ["Начало", route[0]],
          ["Конец", route.at(-1)],
          ["Состояние", "До запуска"],
        ];
  const top = root.querySelector(".df-kpis"),
    bottom = root.querySelector(".df-summaries");
  top.replaceChildren(
    ...keys.map(([name, label, value, tone, status]) => {
      // Preserve the header shortcuts when its counters are displayed on the map.
      const shortcut = status && value && root.closest(".factory-board")?.querySelector('.flow-stats [data-status="' + status + '"]');
      const cell = item(shortcut ? "button" : "div", null, value ? tone : "");
      if (shortcut) cell.onclick = () => shortcut.click();
      const circle = item("span");
      circle.append(icon(name));
      cell.append(circle, item("small", label), item("strong", value ?? "—"));
      return cell;
    }),
  );
  bottom.replaceChildren(
    ...summary.map(([label, value, tone, help]) => {
      const retry = help && board.retryHistory;
      const cell = item(retry ? "button" : "div", null, tone);
      if (retry) cell.onclick = retry;
      cell.title = retry ? "Повторить загрузку истории" : help || label + " · " + value;
      cell.append(item("small", label), item("strong", value ?? "—"));
      return cell;
    }),
  );
}
function secondsLabel(n) {
  if (n == null) return "—";
  if (n < 60) return Math.round(n) + " с";
  if (n < 3600) return Math.round(n / 60) + " мин";
  return (n / 3600).toFixed(1) + " ч";
}
function trend(days, timing) {
  const total = days.reduce((a, d) => a + d.timed, 0);
  const box = panel(timing ? "Время прохождения" : "Задачи с коммитом", timing ? "n = " + total : "7 дней");
  const lines = timing
    ? [
        ["median", "Медиана"],
        ["p90", "P90"],
      ]
    : [
        ["committed", "С коммитом"],
        ["integrated", "В базе"],
      ];
  const max = Math.max(1, ...days.flatMap((day) => lines.map(([k]) => day[k] ?? 0)));
  const format = timing ? secondsLabel : String;
  const graph = item("div", null, "df-trend");
  const svg = (tag) => document.createElementNS("http://www.w3.org/2000/svg", tag);
  const plot = svg("svg");
  plot.setAttribute("viewBox", "0 0 280 66");
  plot.setAttribute("preserveAspectRatio", "none");
  const legend = item("div", null, "df-legend");
  for (const i of [1, 0]) {
    const [key, title] = lines[i];
    const tone = i ? "blue" : "";
    const color = i ? "var(--info)" : "var(--success)";
    const path = svg("path");
    let points = "",
      last = false;
    const dots = [];
    days.forEach((day, j) => {
      const value = day[key];
      if (value == null) {
        last = false;
        return;
      }
      const x = 20 + j * 40,
        y = 62 - (57 * value) / max;
      points += (last ? "L" : "M") + x + "," + y;
      const dot = svg("circle");
      dot.setAttribute("cx", x);
      dot.setAttribute("cy", y);
      dot.setAttribute("r", i ? "3.3" : "2.2");
      dot.setAttribute("fill", color);
      dots.push(dot);
      last = true;
    });
    path.setAttribute("d", points);
    path.setAttribute("fill", "none");
    path.setAttribute("stroke", color);
    path.setAttribute("stroke-width", "1.6");
    plot.append(path, ...dots);
    const values = days.map((d) => d[key]).filter((n) => n != null);
    const label = timing ? format(values.at(-1)) : values.reduce((a, b) => a + b, 0);
    legend.prepend(item("span", title + " " + label, tone));
  }
  graph.append(plot);
  if (timing && !total) graph.append(item("span", "Нет замеров", "df-no-data"));
  for (const day of days) {
    const date = day.date.split("-").reverse().join(".");
    const col = item("div", null, "df-day");
    col.title = [date, ...lines.map(([key, label]) => label + " " + format(day[key])), timing ? "n = " + day.timed : ""]
      .filter(Boolean)
      .join(" · ");
    col.setAttribute("role", "img");
    col.setAttribute("aria-label", col.title);
    col.append(item("small", date.slice(0, 5)));
    graph.append(col);
  }
  box.title = timing
    ? "От старта до завершения последнего успешного запуска задачи, включая ожидание. В легенде — последний день с измерениями."
    : "Текущий статус изменений по дню завершения задачи, местное время сервера";
  box.append(graph, legend);
  return box;
}
function results(days) {
  const box = panel("Итоги работы", "7 дней");
  const groups = [
    ["changed", "Правки кода", ""], ["observe", "Наблюдение", "blue"],
    ["already_fixed", "Уже исправлено", "neutral"], ["close_case", "Без правок", "neutral"],
    ["inconclusive", "Причина неясна", "gold"], ["diagnostics", "Диагностика", "neutral"],
    ["develop", "В разработку", "neutral"], ["unknown", "Нет данных", "neutral"],
  ];
  const rows = item("div", null, "df-breakdown");
  for (const [key, name, tone] of groups) {
    const n = days.every((d) => d.decisions) ? days.reduce((sum, d) => sum + (d.decisions[key] ?? 0), 0) : null;
    if (["develop", "unknown"].includes(key) && !n) continue;
    reading(rows, name, n, tone);
  }
  box.title = "Один исход на завершённую задачу за 7 дней. Правки подтверждены коммитом или изменёнными файлами принятого Build. Наблюдение — решение фабрики без внесения правок.";
  box.append(rows);
  return box;
}
export function renderDashboard({ dashboard, side, hud }, stations, data, inspect) {
  const { board, tasks, openTask, run, events, returns } = data;
  hudMetrics(hud, stations, data);
  const panels = [phases(stations, inspect, run ? events : null)];
  if (board) {
    const days = board.outcomes ?? [];
    updatePanels(side, [
      ...panels,
      capacity(board, tasks),
      attention(tasks, stations, openTask, board.versions[0]?.version),
    ]);
    if (days.length) {
      updatePanels(dashboard, [results(days), trend(days, true), trend(days, false), outcomes(days)]);
    } else {
      const notice = panel("История фабрики", "7 дней");
      notice.style.gridColumn = "1 / -1";
      if (data.demo) {
        notice.append(item("p", "В демоверсии нет запусков фабрики. История и графики доступны в локальном Composer."));
      } else if (board.historyLoading) {
        notice.append(item("p", "Загружаем архив задач и журнал запусков…"));
      } else {
        notice.append(item("p", "Не удалось получить историю за неделю."));
        const retry = item("button", "Загрузить ещё раз");
        retry.onclick = board.retryHistory;
        notice.append(retry);
      }
      updatePanels(dashboard, [notice]);
    }
    return;
  }
  side.replaceChildren();
  if (run) {
    const [current, stats, history] = taskPanels(stations, run, events, returns);
    panels.unshift(current);
    panels.push(stats, history);
  } else {
    const setup = panel("Состав маршрута", "До запуска");
    reading(setup, "Фазы", stations.length);
    reading(
      setup,
      "Этапы",
      stations.reduce((sum, s) => sum + s.rows.length, 0),
    );
    panels.unshift(setup);
  }
  updatePanels(dashboard, panels);
}
function updatePanels(root, panels) {
  // An unrelated board update should not reset scroll or keyboard focus.
  panels.forEach((box, i) => {
    const old = root.children[i];
    if (!old) root.append(box);
    else if (!old.isEqualNode(box)) {
      const scroll = old.querySelector(".df-scroll")?.scrollTop;
      old.replaceWith(box);
      if (scroll && box.querySelector(".df-scroll")) box.querySelector(".df-scroll").scrollTop = scroll;
    }
  });
  while (root.children.length > panels.length) root.lastElementChild.remove();
}
