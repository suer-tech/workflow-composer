import { useEffect, useRef, useState } from "react";
import { definePluginApp, useBbNavigate, useRpc } from "@get-bb/plugin-sdk/app";
import type { rpcContract } from "./server";
import type { Action, Board, Project } from "./composer";
import "./style.css";

const phases: Record<string, string> = {
  intake: "Intake",
  enrich: "Enrich",
  architect: "Architect",
  plan: "Plan",
  test_first: "Test-First",
  build: "Build",
  verify: "Verify",
  review: "Review",
  approve: "Approve",
  complete: "Commit",
  report: "Отчёт",
};
const states: Record<string, string> = {
  waiting: "Ждёт решения",
  running: "В работе",
  created: "Ручной запуск",
  queued: "В очереди",
  failed: "Ошибка",
  done: "Готово",
  stopped: "Остановлена",
  cancelled: "Снята",
};
const intake: Record<string, string> = {
  idle: "Ожидает запуска",
  open: "Приём открыт",
  working: "Идёт проверка",
  paused: "Приём на паузе",
  full: "Очередь заполнена",
  filled: "Пакет принят",
  closed: "Приём завершён",
  off: "Приём выключен",
  error: "Ошибка приёма",
};
const commands: Record<Action, [string, string]> = {
  start: ["Запустить приём", "Новые сигналы могут запустить агентов по правилам фабрики."],
  next: [
    "Следующий пакет",
    "Откроется приём следующего пакета. Новые задачи могут запустить агентов.",
  ],
  resume: [
    "Продолжить приём",
    "Приём сигналов продолжится с текущего места. Возможен автозапуск агентов.",
  ],
  pause: [
    "Пауза приёма",
    "Новые сигналы перестанут поступать. Очередь и текущие запуски продолжат работу.",
  ],
  pause_queue: [
    "Пауза очереди",
    "Следующие задачи останутся в очереди. Приём и текущие запуски продолжат работу.",
  ],
  resume_queue: ["Продолжить очередь", "Фабрика сможет автоматически запускать задачи из очереди."],
};
const paths: Record<string, string> = {
  intake: "M4 13h5l1 3h4l1-3h5M4 13l3-9h10l3 9v7H4z",
  enrich: "M10 3a7 7 0 1 0 .1 0M15 15l6 6M7 10h6m-3-3v6",
  architect: "M9 3h6v5H9zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4",
  plan: "M5 5h2m4 0h8M5 12h2m4 0h8M5 19h2m4 0h8",
  test_first: "M9 3h6m-5 0v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8",
  build: "M8 6l-6 6 6 6m8-12 6 6-6 6m-6 2 4-16",
  verify: "M12 2l8 3v6q0 7-8 11-8-4-8-11V5zM8 12l3 3 5-6",
  review: "M2 12Q12 -3 22 12 12 27 2 12M12 9a3 3 0 1 0 .1 0",
  approve: "M12 2a10 10 0 1 0 .1 0M7 12l3 3 6-6",
  complete: "M2 12h5m10 0h5M12 7a5 5 0 1 0 .1 0",
  refresh: "M20 5v6h-6M20 11a8 8 0 1 0-1 6",
  pause: "M8 5v14m8-14v14",
  play: "M6 4v16l13-8z",
};
function Icon({ name }: { name: string }) {
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  );
}
function message(e: unknown) {
  return e instanceof Error ? e.message.slice(0, 250) : "Не удалось связаться с сервером";
}
function MapView({
  board,
  selected,
  filter,
}: {
  board: Board;
  selected: string;
  filter: (id: string) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [cols, resize] = useState(2);
  useEffect(() => {
    const observer = new ResizeObserver(([e]) =>
      resize(e.contentRect.width > 745 ? 5 : e.contentRect.width < 262 ? 1 : 2),
    );
    observer.observe(box.current!);
    return () => observer.disconnect();
  }, []);
  const tasks = board.tasks.filter((t) => !["done", "stopped", "cancelled"].includes(t.status));
  const lane = (t: Board["tasks"][number]) => t.phase || "intake";
  const lanes = [...board.phases];
  if (tasks.some((t) => !lanes.includes(lane(t)))) lanes.push("other");
  return (
    <div
      ref={box}
      className="wc-map"
      style={{ gridTemplateColumns: "repeat(" + cols + ",minmax(0,1fr))" }}
    >
      {lanes.map((id, i) => {
        const row = Math.floor(i / cols),
          reverse = row % 2,
          col = i % cols;
        const items = tasks.filter((t) =>
          id === "other" ? !board.phases.includes(lane(t)) : lane(t) === id,
        );
        const active =
          items.some((t) => t.status === "running") ||
          (id === "intake" && board.status === "working");
        const attention = items.some((t) => ["failed", "waiting"].includes(t.status));
        return (
          <button
            key={id}
            style={{ gridRow: row + 1, gridColumn: reverse ? cols - col : col + 1 }}
            data-mode={attention ? "attention" : active ? "active" : items.length ? "ready" : ""}
            data-arrow={
              i === lanes.length - 1 ? "" : col === cols - 1 ? "down" : reverse ? "left" : "right"
            }
            aria-pressed={selected === id}
            onClick={() => filter(id === selected ? "" : id)}
          >
            <span>
              <Icon name={id === "other" ? "plan" : id} />
              {phases[id] || "Вне карты"}
            </span>
            <small>
              {items.length
                ? items
                    .slice(0, 2)
                    .map((t) => "#" + t.number)
                    .join("  ") + (items.length > 2 ? " +" + (items.length - 2) : "")
                : id === "intake"
                  ? intake[board.status]
                  : "—"}
            </small>
          </button>
        );
      })}
    </div>
  );
}

function Factory({
  project,
  taskId,
  open,
}: {
  project: Project;
  taskId: string;
  open: (id: string) => void;
}) {
  const rpc = useRpc<typeof rpcContract>();
  const [board, setBoard] = useState<Board>();
  const [offline, setOffline] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [pending, confirm] = useState<{ action: Action; stamp: string }>();
  const [selected, filter] = useState("");
  const [last, setLast] = useState("");
  const [tick, reload] = useState(0);
  const [history, showHistory] = useState(false);
  const id = project.id;
  useEffect(() => {
    if (busy) return;
    let stopped = false,
      timer: number | undefined,
      since: string | undefined,
      reading = false;
    let day = "";
    async function read() {
      if (reading || document.hidden || stopped) return;
      reading = true;
      window.clearTimeout(timer);
      try {
        const today = new Date().toDateString();
        const data = await rpc.call("board", since && day === today ? { id, since } : { id });
        if (stopped) return;
        if (data) {
          setBoard(data);
          since = data.stamp;
          day = today;
        }
        setLast(new Date().toLocaleTimeString("ru-RU"));
        setOffline("");
      } catch (e) {
        if (!stopped) setOffline(message(e));
      } finally {
        reading = false;
        if (!stopped) timer = window.setTimeout(read, 3000);
      }
    }
    void read();
    document.addEventListener("visibilitychange", read);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", read);
    };
  }, [id, rpc, busy, tick]);
  async function send() {
    if (!pending || busy || offline || pending.stamp !== board?.stamp) return;
    setBusy(true);
    setError("");
    confirm(undefined);
    try {
      setBoard(await rpc.call("control", { id, ...pending }));
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  const actionButton = (cmd: Action | null) => (
    <button
      disabled={!cmd || !!offline || busy}
      onClick={() => {
        if (cmd && board) {
          setError("");
          confirm({ action: cmd, stamp: board.stamp });
        }
      }}
    >
      {cmd && <Icon name={cmd.startsWith("pause") ? "pause" : "play"} />}
      {cmd ? commands[cmd][0] : "Приём недоступен"}
    </button>
  );
  const tasks = board?.tasks ?? [];
  const terminal = (t: (typeof tasks)[number]) =>
    ["done", "stopped", "cancelled"].includes(t.status);
  const live = tasks.filter((t) => !terminal(t));
  const list = history
    ? tasks.filter(terminal).reverse()
    : live.filter(
        (t) =>
          !selected ||
          (selected === "other"
            ? !board?.phases.includes(t.phase || "intake")
            : (t.phase || "intake") === selected),
      );
  const task = tasks.find((t) => t.id === taskId);
  return (
    <>
      <div className="wc-line">
        <span className="wc-live" data-off={!!offline}>
          {offline ? "Связь потеряна" : last ? "Обновлено " + last : "Подключение…"}
        </span>
        <button aria-label="Обновить карту" onClick={() => reload((v) => v + 1)} disabled={busy}>
          <Icon name="refresh" />
        </button>
      </div>
      {(offline || error) && <div role="alert">{offline || error}</div>}
      {board && (
        <>
          <div className="wc-stats">
            {[
              ["queued", "В очереди"],
              ["running", "В работе"],
              ["waiting", "Решения"],
              ["done", "За сегодня"],
            ].map(([key, title]) => (
              <div key={key}>
                <b>{key === "done" ? board.today : live.filter((t) => t.status === key).length}</b>
                {title}
              </div>
            ))}
          </div>
          <div className="wc-state">
            <strong>
              {intake[board.status] || board.status}
              {board.limit ? " · " + board.accepted + "/" + board.limit : ""}
            </strong>
            <span>{board.queuePaused ? "Очередь на паузе" : "Очередь активна"}</span>
          </div>
          {board.warning && <div role="alert">Проверьте журнал приёма в Composer.</div>}
          {pending ? (
            <div className="wc-confirm" role="group" aria-label="Подтверждение">
              <strong>
                {project.factory} · {commands[pending.action][0]}?
              </strong>
              <p>
                {pending.stamp !== board.stamp
                  ? "Карта изменилась. Выберите действие заново."
                  : commands[pending.action][1]}
              </p>
              <div className="wc-actions">
                <button onClick={() => confirm(undefined)}>Отмена</button>
                <button
                  disabled={busy || !!offline || pending.stamp !== board.stamp}
                  onClick={send}
                >
                  Подтвердить
                </button>
              </div>
            </div>
          ) : (
            <div className="wc-actions">
              {actionButton(board.intakeAction)}
              {actionButton(board.queuePaused ? "resume_queue" : "pause_queue")}
            </div>
          )}
          <h2>
            Карта фабрики <small>{board.version && "v" + board.version}</small>
          </h2>
          <MapView
            board={board}
            selected={selected}
            filter={(key) => {
              filter(key);
              showHistory(false);
              if (taskId) open("");
            }}
          />
          <div className="wc-line">
            <h2>
              {history
                ? "Последние задачи"
                : selected
                  ? phases[selected] || "Вне карты"
                  : "Активные задачи"}{" "}
              · {list.length}
            </h2>
            <button
              onClick={() => {
                if (taskId) open("");
                if (!selected) showHistory(!history);
                filter("");
              }}
            >
              {selected ? "Сбросить" : history ? "Активные" : "История"}
            </button>
          </div>
          {taskId && (
            <div className="wc-detail">
              <button onClick={() => open("")}>Закрыть</button>
              {task ? (
                <>
                  <strong>
                    #{task.number} · {states[task.status]}
                  </strong>
                  <p>{task.title}</p>
                  <small>
                    {[
                      phases[task.phase || "intake"],
                      task.story_id,
                      task.stage,
                      task.reviewer,
                      task.check_name,
                      task.decision,
                      task.version && "v" + task.version,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </small>
                </>
              ) : (
                "Задача вне текущей выборки"
              )}
            </div>
          )}
          {!list.length && <p className="wc-empty">Здесь пока нет задач</p>}
          {list.map((t) => (
            <button
              key={t.id}
              className="wc-task"
              aria-pressed={t.id === taskId}
              onClick={() => open(taskId === t.id ? "" : t.id)}
            >
              <strong>
                #{t.number} · {phases[t.phase || "intake"] || t.phase}
              </strong>
              <small>{states[t.status] || t.status}</small>
              <span>{t.title.split("\n")[0]}</span>
            </button>
          ))}
        </>
      )}
    </>
  );
}

function Page({ subPath }: { subPath: string }) {
  const rpc = useRpc<typeof rpcContract>();
  const nav = useBbNavigate();
  const [projects, setProjects] = useState<Project[]>();
  const [error, setError] = useState("");
  const [attempt, retry] = useState(0);
  const [id, taskId = ""] = subPath.split("/");
  useEffect(() => {
    let stopped = false;
    setError("");
    rpc.call("factories").then(
      (data) => {
        if (!stopped) setProjects(data);
      },
      (e) => {
        if (!stopped) setError(message(e));
      },
    );
    return () => {
      stopped = true;
    };
  }, [rpc, attempt]);
  const current = projects?.find((p) => p.id === id);
  const go = (pid: string, task?: string) =>
    nav.toPluginPanel("factory", { subPath: task ? pid + "/" + task : pid });
  useEffect(() => {
    if (!id && projects?.length)
      nav.toPluginPanel("factory", { subPath: projects[0].id, replace: true });
  }, [id, projects, nav]);
  return (
    <div className="wc-shell" lang="ru">
      <main>
        <h1>Выбор фабрики</h1>
        {!!projects?.length && (
          <select
            aria-label="Фабрика"
            value={current?.id || ""}
            onChange={(e) => go(e.target.value)}
          >
            {!current && (
              <option value="" disabled>
                Выберите фабрику
              </option>
            )}
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.factory}
                {p.name !== p.factory ? " · " + p.name : ""}
              </option>
            ))}
          </select>
        )}
        {current ? (
          <Factory
            key={current.id}
            project={current}
            taskId={taskId}
            open={(task) => go(current.id, task)}
          />
        ) : (
          <p className="wc-empty">
            {error ||
              (projects
                ? id
                  ? "Выберите доступную фабрику"
                  : "Создайте фабрику в Composer и включите Intake."
                : "Загружаем фабрики…")}
          </p>
        )}
        {current && error && <div role="alert">{error}</div>}
        <button className="wc-reload" onClick={() => retry((v) => v + 1)}>
          Обновить список фабрик
        </button>
      </main>
    </div>
  );
}
export default definePluginApp((app) => {
  app.slots.navPanel({
    id: "factory",
    title: "Workflow Composer",
    icon: "Workflow",
    path: "factory",
    component: Page,
  });
});
