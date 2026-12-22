// Both the route and the expanded editor use the same component keys.
const steps = {
  use_glossary: "Добавляет термины из глоссария проекта, чтобы агент одинаково понимал названия и понятия в задаче.",
  briefing: "Уточняет требования до начала работы. Можно выбрать глубину опроса и того, кто отвечает на вопросы.",
  use_kb: "Добавляет архитектурные правила проекта, чтобы решение учитывало принятые ограничения.",
  code_research: "Агент изучает существующий код и отмечает, какие части проекта затронет задача.",
  enrichment: "Объединяет постановку и собранные сведения в контекст для следующих фаз. Черновик можно отдать человеку на правку.",
  design: "Описывает техническое решение, связи между компонентами и ограничения до составления плана.",
  mermaid: "Добавляет в технический дизайн схему Mermaid, чтобы показать связи между компонентами.",
  engine: "Определяет, по какой методике агент подготовит план реализации задачи.",
  decomposition_mode: "Планировщик задаёт формат плана. Если у задачи уже есть утверждённые Story, используются они. Иначе здесь можно выбрать автоматическое предложение, ручное разбиение или выполнение задачи целиком.",
  decomposition_approval: "При автоматическом разбиении человек проверяет предложенные Epic и Story до начала реализации.",
  cfg: "Строит схему ветвлений сценария, чтобы при подготовке тестов учесть разные пути выполнения.",
  scope_graph: "Проверяет, что карта ветвлений охватывает нужные сценарии до написания тестов.",
  scope_hierarchy: "Проверяет объём и границы каждой Story перед согласованием разбиения.",
  tests: "Агент пишет тесты до реализации Story. Они фиксируют ожидаемое поведение кода.",
  implementation: "Агент реализует текущую Story в рабочем дереве задачи и исправляет найденные дефекты.",
  classification: "Определяет, какие части проекта затронули изменения. От этого может зависеть участие человека в приёмке.",
  post_code: "Агент пишет тесты по готовой реализации. Шаг выполняется только при выключенной фазе Test-First.",
  language: "Определяет, какие команды проекта использовать для выбранных проверок.",
  "check:test": "Запускает тесты проекта, чтобы проверить поведение кода после изменений.",
  "check:lint": "Линтер ищет ошибки и нарушения правил оформления кода.",
  "check:mutation": "Проверяет, заметят ли тесты намеренно внесённые изменения в код.",
  "check:sast": "Ищет возможные проблемы безопасности в исходном коде. Результаты поступают в Review.",
  "check:dast": "Проверяет поведение работающего приложения на проблемы безопасности. Результаты поступают в Review.",
  "check:complexity": "Собирает показатели сложности кода для сравнения с порогами в Review.",
  "check:coverage": "Измеряет, какую часть кода затрагивают тесты. Помогает увидеть непроверенные участки.",
  results: "Сводит результаты команд. Если проверка не прошла, Story может вернуться в Build для исправления.",
  trigger: "Определяет, когда запускать ревью кода. Можно выбрать проверку сразу после реализации, перед коммитом или вручную.",
  adversarial: "Отдельный агент перепроверяет замечания ревьюеров по коду и отсеивает ложные срабатывания.",
  thresholds: "Сравнивает метрики из Verify с заданными пределами. Пустое поле отключает соответствующий порог.",
  verdict: "Объединяет замечания ревьюеров, результаты проверок и метрики, чтобы решить, нужны ли исправления в Build.",
  clean_runs_required: "Задаёт число успешных раундов Review подряд. Автоматический режим допускает один раунд для небольшого проверенного изменения. При замечаниях отсчёт начинается заново.",
  condition: "Определяет, когда нужна приёмка человеком. Её можно запрашивать всегда или при срабатывании выбранных условий.",
  gate: "Общие настройки проверки результата фазы. Индивидуальные настройки ревьюера имеют приоритет.",
  human: "Останавливает выполнение для решения человека. Он может принять результат фазы или вернуть его с замечаниями.",
  commit: "После успешного завершения собирает изменения всех Story этой задачи в один коммит.",
};

const roles = {
  judge: "сопоставляет результат с требованиями задачи и выявляет пропуски и лишнюю работу",
  security: "ищет риски для безопасности и ошибки в работе с данными и правами доступа",
  correctness: "проверяет логику, граничные случаи и соответствие требованиям",
  test_completeness: "проверяет, что тесты охватывают основные сценарии, ошибки и граничные случаи",
  architecture_compliance: "сверяет решение с архитектурой проекта и принятыми ограничениями",
  adversarial: "перепроверяет замечания и выявляет ложные срабатывания",
};

const settings = {
  depth: "Определяет, насколько подробно агент будет уточнять требования во время брифинга.",
  respondent: "Выберите, кто отвечает на вопросы брифинга — человек или группа ИИ-агентов.",
  browser_tool: "Разрешает агенту использовать браузер в Build, чтобы проверить поведение интерфейса.",
  max_corrections: "Общий лимит возвратов из Verify и Review в Build для одной Story. При исчерпании попыток решение принимает человек.",
  max_retries: "Сколько раз повторить эту же фазу при отклонении её результата. Ноль сразу передаёт решение человеку.",
  human_condition: "После проверки агентами можно запрашивать решение человека всегда или только при замечаниях.",
  threshold_verdict: "Определяет, продолжать ли работу при превышении порога или вернуть Story на исправление.",
  cyclomatic: "Предел числа независимых путей выполнения кода. Высокое значение указывает на множество ветвлений.",
  cognitive: "Предел сложности чтения кода. Вложенные условия и циклы повышают этот показатель.",
  duplication: "Максимальная допустимая доля повторяющегося кода в процентах.",
  crap: "Предел индекса CRAP. Высокий риск возникает, когда сложный код слабо покрыт тестами.",
  ddd_core: "Запрашивает приёмку, если изменения затронули ключевую бизнес-логику проекта.",
  security: "Запрашивает приёмку при подтверждённом замечании по безопасности.",
  contract: "Запрашивает приёмку, если изменился внешний контракт проекта.",
};

function stepHelp(phase, key, projectReview = false) {
  if (projectReview && key === "trigger") return "Начать ревью проекта сразу или дождаться подтверждения. Git не требуется.";
  if (projectReview && key === "verdict") return "Результаты ревью проекта сохраняются в отчёте. Код остаётся без изменений.";
  if (projectReview && key === "clean_runs_required") return "Сколько успешных раундов провести подряд. При замечаниях проверка завершается с отчётом.";
  if (phase === "approve" && key === "human") return "Человек принимает общий результат или возвращает выбранные Story на доработку. Заключения агентов носят рекомендательный характер.";
  if (phase === "approve" && key === "gate") return "Здесь можно задать общую модель и инструкцию для агентов, которые дают рекомендации перед приёмкой.";
  if (key.startsWith("threshold:")) return settings[key.slice(10)];
  if (key.startsWith("role:") || key.startsWith("reviewer:")) {
    if (key === "reviewer:judge" && phase === "enrich") return "Судья проверяет, откуда взялись новые требования. В его настройках выберите, кто решает спорные вопросы.";
    if (key === "reviewer:judge" && phase === "plan") return "Судья проверяет план и отдельно оценивает автоматически предложенные Story перед согласованием.";
    if (key === "reviewer:judge" && phase === "test_first") return "Если включена карта ветвлений, Судья проверит её до записи тестов. Затем оценит готовые тесты.";
    const role = key.slice(key.indexOf(":") + 1);
    const action = Object.hasOwn(roles, role) ? roles[role] : "оценивает результат по инструкции для этой роли";
    if (key.startsWith("role:")) return (projectReview ? "При ревью проекта агент " : "При ревью изменений Story агент ") + action + ".";
    if (phase === "approve") return "Агент " + action + " и даёт рекомендацию для приёмки.";
    return "При проверке результата фазы агент " + action + ".";
  }
  return steps[key];
}

function fieldHelp(input) {
  if (input.hasAttribute("data-reviewer-model")) return "Отдельная модель для этой роли. Без переопределения ревьюер использует общую модель.";
  const prompt = input.closest("[data-prompt-role]")?.dataset.promptRole;
  if (prompt === "executor") return "Инструкция для агента, который выполняет эту фазу. Сохраняется для следующих запусков проекта.";
  if (prompt === "reviewer") return "Общая инструкция для ревьюеров. Она применяется, если у роли нет собственной инструкции.";
  if (prompt) return "Индивидуальная инструкция для этой роли. Заменяет общую инструкцию ревьюеров.";
  if (input.dataset.setting === "model") return input.closest(".timeline-general") ?
    "Модель агента, который выполняет эту фазу. По умолчанию используется модель окружения." :
    "Модель для всех ревьюеров фазы, у которых нет собственной настройки.";
  return settings[input.dataset.setting];
}

export function mountPhaseHelp(route) {
  const tooltip = document.createElement("div");
  tooltip.className = "phase-tooltip";
  tooltip.id = "phase-tip-" + crypto.randomUUID();
  tooltip.setAttribute("role", "tooltip");
  let active, timer;

  function highlightEpic(anchor) {
    if (anchor.dataset.kind !== "epic") return;
    for (const marker of route.querySelectorAll(".run-marker")) {
      marker.dataset.related = String(marker.dataset.epicId === anchor.dataset.id);
    }
  }

  function hide() {
    clearTimeout(timer);
    if (active?.dataset.kind === "epic") {
      for (const marker of route.querySelectorAll(".run-marker[data-related]")) delete marker.dataset.related;
    }
    active?.removeAttribute("aria-describedby");
    active = null;
    tooltip.remove();
  }
  function show(target, anchor) {
    if (!route.contains(target)) return;
    tooltip.classList.toggle("marker-tip",anchor.classList.contains("run-marker"));
    tooltip.dataset.status = anchor.dataset.status || "";
    const {detail, help} = anchor.dataset;
    if (detail) {
      const heading = document.createElement("strong");
      heading.textContent = detail;
      tooltip.replaceChildren(heading, help.slice(detail.length).trimStart());
    } else tooltip.textContent = help;
    (anchor.closest("dialog") || document.body).append(tooltip);
    const box = (anchor.classList.contains("run-marker") ? anchor.parentElement : anchor).getBoundingClientRect();
    const {width, height} = tooltip.getBoundingClientRect();
    const gap = 10;
    const clamp = (value, size, limit) => Math.max(gap, Math.min(value, limit - size - gap));
    let x = box.right + gap, y = box.top + (box.height - height) / 2;
    if (x + width + gap > window.innerWidth) {
      x = box.left - width - gap;
      if (x < gap) {
        x = box.left;
        y = box.top > height + 2 * gap ? box.top - height - gap : box.bottom + gap;
      }
    }
    tooltip.style.left = clamp(x, width, window.innerWidth) + "px";
    tooltip.style.top = clamp(y, height, window.innerHeight) + "px";
    target.setAttribute("aria-describedby", tooltip.id);
  }
  function reveal(event) {
    if (event.pointerType === "touch") return;
    const focused = event.type === "focusin";
    if (focused && !event.target.matches(":focus-visible")) return;
    const anchor = event.target.closest("[data-help]");
    const target = focused ? event.target : anchor;
    if (target === active) {
      if (tooltip.isConnected) clearTimeout(timer);
      return;
    }
    hide();
    if (!anchor) return;
    active = target;
    highlightEpic(anchor);
    // Scrolling into view can finish just after pointerover or focusin.
    timer = setTimeout(() => {
      if (focused ? target === document.activeElement : anchor.matches(":hover")) show(target, anchor);
      else hide();
    }, focused ? 60 : 280);
  }
  function leave(event) {
    if (event.type === "pointerout" && (event.pointerType==="touch" || active?.contains(event.relatedTarget))) return;
    if (event.type === "pointerout" && tooltip.matches(".marker-tip") && tooltip.isConnected) {
      clearTimeout(timer);
      timer=setTimeout(hide,160);
      return;
    }
    hide();
  }
  const listeners = new AbortController();
  const options = {signal:listeners.signal};
  tooltip.addEventListener("pointerenter",()=>clearTimeout(timer),options);
  tooltip.addEventListener("pointerleave",hide,options);
  route.addEventListener("pointerover", reveal, options);
  route.addEventListener("pointerout", leave, options);
  route.addEventListener("focusin", reveal, options);
  route.addEventListener("focusout", leave, options);
  document.addEventListener("pointerdown", event => {
    if (tooltip.contains(event.target)) return;
    const anchor=event.target.closest(".run-marker");
    const toggle=active!==anchor;
    hide();
    if (anchor && route.contains(anchor) && toggle && event.pointerType==="touch") {
      active=anchor;
      highlightEpic(anchor);
      show(anchor,anchor);
    }
  }, options);
  window.addEventListener("scroll", event => {
    if (tooltip.isConnected && event.target!==tooltip) hide();
  }, {...options, capture:true});
  window.addEventListener("resize", hide, options);
  window.addEventListener("keydown", hide, options);

  function refresh() {
    // Asynchronous prompt loading can refresh help during the hover delay.
    if (!active || !route.contains(active)) hide();
    for (const lane of route.querySelectorAll("[data-lane]")) {
      const phase = lane.dataset.lane;
      const projectReview = lane.hasAttribute("data-project-review");
      for (const title of lane.querySelectorAll(".timeline-stage-title")) {
        const stage = title.parentElement.dataset.stage;
        if (stage === "gate") title.dataset.help = phase === "approve" ? stepHelp(phase, "gate") :
          "Отметьте агентов и при необходимости добавьте решение человека. Если снять все флажки, фаза завершится без проверки на выходе.";
        if (stage === "finish") title.dataset.help = stepHelp(phase, {plan:"decomposition_mode", review:"clean_runs_required", approve:"human"}[phase], projectReview);
      }
      for (const bar of lane.querySelectorAll("[data-step]")) {
        const description = stepHelp(phase, bar.dataset.step, projectReview);
        const explanation = [description, bar.dataset.limitHint].filter(Boolean).join(" ");
        bar.dataset.help = [bar.dataset.detail, explanation].filter(Boolean).join("\n");
        if (bar.closest(".lane-content")) {
          bar.setAttribute("role","button");
          bar.setAttribute("aria-haspopup","dialog");
        }
        if (!bar.querySelector("input, button, summary, select, textarea")) bar.tabIndex = 0;
      }
      for (const field of lane.querySelectorAll(".graph-field")) {
        const text = fieldHelp(field.querySelector("input,select,textarea"));
        if (text) field.dataset.help = text;
      }
    }
  }
  return {refresh, destroy() { hide(); listeners.abort(); }};
}
