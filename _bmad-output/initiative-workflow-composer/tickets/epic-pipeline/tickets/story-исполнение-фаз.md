---
id: 1
type: story
title: "Исполнение фаз"
parent: epic-pipeline
covers: ["E07-REQ-01","E07-REQ-03","E07-REQ-04","E07-REQ-05","E07-REQ-06","E07-REQ-07","E07-REQ-08","E07-REQ-09","E07-REQ-10","E07-REQ-11","E07-REQ-12","E07-REQ-13","E07-REQ-14","E07-REQ-15","E07-REQ-16","E07-REQ-17","E07-REQ-18","E07-REQ-19","E07-REQ-20","E07-REQ-21","E07-REQ-31","E07-REQ-32","E07-REQ-35","E07-REQ-36","E07-REQ-37","E07-REQ-38","E07-REQ-39","E07-REQ-40"]
invariants: ["INV-1","INV-2","INV-3","INV-4"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md","_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md","docs/workflow-composer-source.md","_bmad-output/notes/workflow-composer-source.md"]
after: []
risk: high
refined: true
---

# 7.1 — Исполнение фаз

Пользователь запускает настроенный граф, получает результаты проверок, общую приёмку при активном Approve и отчёт. Исполнитель передаёт карте 7.2 текущую фазу и переходы.

## Requirements

- **E07-REQ-01** — The executor shall follow the initiative’s eight-phase order for enabled phases.
- **E07-REQ-03** — IF Build is off, THEN the executor shall omit Verify, Review and Approve even when the preset enables them.
- **E07-REQ-04** — WHEN Build runs for multiple stories, the executor shall apply the enabled Test-First through Review sequence to each story individually.
- **E07-REQ-05** — WHEN every story completes its enabled cycle successfully and Approve applies, the executor shall request one decision on the combined task result.
- **E07-REQ-06** — WHEN an enabled phase produces output, the executor shall route that output according to its Off, Agent, Human or Hybrid setting.
- **E07-REQ-07** — WHEN the agent accepts output in Hybrid mode, the executor shall present that output to the human reviewer.
- **E07-REQ-08** — IF a reviewer rejects output with retries available, THEN the executor shall give that feedback to the same phase on its next attempt.
- **E07-REQ-09** — IF the final Plan attempt is rejected, THEN the executor shall pause the task until a human decides how to proceed.
- **E07-REQ-10** — WHEN Plan enters that pause, Composer shall show the last rejected revision alongside the comments on it.
- **E07-REQ-11** — IF an enabled Verify test or linter exits unsuccessfully, THEN the executor shall withhold Review for that story.
- **E07-REQ-12** — IF Verify fails or Review confirms a defect within the correction allowance, THEN the executor shall send that story back to Build.
- **E07-REQ-13** — IF another correction would exceed the limit, THEN the executor shall request human intervention using the configured escalation rule.
- **E07-REQ-14** — WHEN the user requests Rework, Composer shall offer all stories or only the stories that failed acceptance.
- **E07-REQ-15** — WHEN the user chooses a return phase, Composer shall list only launch-enabled members of Enrich, Architect, Plan and Build.
- **E07-REQ-16** — WHEN a story returns from Approve, the executor shall start its rework at the phase chosen for that story.
- **E07-REQ-17** — WHEN a run completes, Composer shall produce `summary_report.md` even on the Enrich → Plan route.
- **E07-REQ-18** — WHEN a run finishes, Composer shall persist actual token counts and costs attributable to each executed phase and agent in SQLite.
- **E07-REQ-19** — WHEN coverage measurements exist, the report shall show the measured code and branch coverage values.
- **E07-REQ-20** — The executor shall make the same transition for identical check outcomes across different measured coverage percentages.
- **E07-REQ-21** — WHEN dispatching an executor or reviewer call, Composer shall pass the Codex CLI model ID configured for that role.
- **E07-REQ-31** — The executor shall pass a story through Review only after the configured number of consecutive clean reviews.
- **E07-REQ-32** — WHEN a task completes with automatic commit enabled, Composer shall deliver its changes according to the selected commit and merge options.
- **E07-REQ-35** — WHEN a human accepts the paused plan, the executor shall resume from that version at the next enabled phase or completion.
- **E07-REQ-36** — WHILE Plan is paused after its last rejection, Composer shall let the user revise the rejected text.
- **E07-REQ-37** — WHILE Plan is paused after its last rejection, Composer shall let the user raise its retry allowance.
- **E07-REQ-38** — WHEN the user returns Plan with a higher allowance, the executor shall give the agent the plan together with the review comments.
- **E07-REQ-39** — WHEN a human directly accepts an edited plan, the executor shall resume immediately using the edited text.
- **E07-REQ-40** — WHEN a human requests review of a manual edit, the configured Plan gate shall receive that exact revision.

## Invariants & Boundaries

- INV-1 — Восемь фаз в одном порядке
- INV-2 — Пропуск Verify, Review и Approve при выключенном Build
- INV-3 — Единая приёмка задачи
- INV-4 — Отчёт и расход при запуске Enrich и Plan

7.1 передаёт карте 7.2 текущую фазу, результат проверки и переход. Для проверки переходов в 7.1 можно подать готовые две стори, результаты команд, ответы агентов и параметры эскалации и завершения. Расход и отчёт проверяются по записи этого запуска в SQLite и по файлу отчёта.

В сквозном сценарии отдельный worktree задачи предоставляет 0.2, команды Verify — 0.3, сессии стори и вызовы Codex CLI — 3.1. Настройки эскалации и автокоммита задаёт эпик 2. Согласованный сценарий эпика с проверкой реальных сессий в общем worktree задачи выполняется при интеграции.

## Verification

| Требования E07-REQ | Как проверить | Ожидаемый результат |
| --- | --- | --- |
| 01, 03, 17–18 | В пресете включены Verify, Review и Approve. Оставить из первых пяти фаз только Enrich и Plan. Принять план после проверки агентом. | Исполняются Enrich и Plan в этом порядке. После Plan появляется `summary_report.md`. В SQLite токены и стоимость различимы по фазе и агенту, включая ревьюера Plan. Суммы совпадают с данными вызовов. У пропущенных фаз нет вызовов и начислений. |
| 04–05, 11–12, 19–20 | Провести две стори через Test-First, Build, Verify и Review. Первую довести до конца Review. Во второй при проверке выхода из Verify в режиме Off поочерёдно проверить сбой тестов и сбой линтера. Затем дать успешный результат с измеренным покрытием. | До исправления второй стори её следующий вызов — Build. Первая сохраняет результат. После исправления вторая проходит Verify и Review независимо от процента покрытия. Один общий Approve приходит после успеха обеих. Отчёт содержит измеренные значения покрытия кода и веток. |
| 13 | В отдельном запуске исчерпать заданный лимит исправлений и снова вернуть ошибку тестов. | Исполнитель запрашивает вмешательство человека по переданным настройкам эскалации. До решения человека нового автоматического исправления нет. |
| 06–10, 21 | Проверить Plan с Off, Agent, Human и Hybrid. В Hybrid отклонить план дважды при одном разрешённом повторе. | Off пропускает проверку. Agent использует выбранную модель ревьюера, Human ждёт человека, Hybrid сначала вызывает агента. После первого отказа исполнитель получает замечания, после последнего человек получает актуальный план и замечания. Вызовы исполнителя используют выбранную для него модель. |
| 35–40 | Начать каждую ветку из паузы Plan. Принять план, изменить и принять, изменить и отправить на Hybrid, увеличить лимит с одного до двух и вернуть агенту. | В обоих вариантах принятия Build получает принятую версию, а если Plan был последним, формируется отчёт. При отправке на Hybrid агент получает ручную правку, после его принятия решение принимает человек. При увеличении лимита агент получает план с замечаниями. Отклонение новой версии снова ставит задачу на паузу с актуальным планом и замечаниями. |
| 14–16 | На общем Approve вернуть только не прошедшую приёмку стори, затем повторить сценарий с возвратом всех. Проверить четыре назначения и вариант с выключенным Architect. | Каждая возвращённая стори начинает с выбранной фазы из включённых при запуске Enrich, Architect, Plan и Build. Остальные сохраняют результат. После доработки снова доступна общая приёмка. |
| 12, 31–32 | Получить подтверждённый дефект в Review между двумя чистыми прогонами. После исправления успешно завершить задачу с включённым автокоммитом. Повторить с выключенным. | Дефект возвращает стори в Build и прерывает серию чистых ревью. Завершение применяет выбранные настройки коммита и слияния. При выключенном автокоммите автоматический коммит отсутствует. |

## Notes

Предварительная оценка риска: high. Ошибка перехода может пропустить обязательную проверку или запросить приёмку незавершённой задачи.
Дополнительная проверка: отклонить последнюю разрешённую попытку Plan при двух одновременно открытых задачах. Убедиться, что на паузе находится нужная задача и человеку показан её план.

[Требования эпика и согласованные сценарии](../epic-pipeline.md) · [Инварианты инициативы](../../../initiative-workflow-composer.md#invariants)
