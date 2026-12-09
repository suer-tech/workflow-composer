---
type: epic
title: "Эпик 7. Единый эталонный граф воркфлоу (Master Pipeline) и Конструктор"
parent: initiative-workflow-composer
covers: [CAP-7]
invariants: [INV-1, INV-2, INV-3, INV-4]
refined: true
sources: ["_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "docs/workflow-composer-source.md", "_bmad-output/notes/workflow-composer-source.md"]
---

# Эпик 7. Единый эталонный граф воркфлоу (Master Pipeline) и Конструктор

## Outcome

Пользователь редактирует и наблюдает один и тот же граф из восьми фаз. Конфигурация сохраняется в SQLite.

## Boundaries

Исходные стори этого эпика:

- **7.1** — Архитектура Master Pipeline и универсальный блок проверки (Phase Gate)
- **7.2** — Визуализация конструктора и монитора выполнения в UI
- **7.3** — Единый формат хранения конфига воркфлоу (JSON в SQLite)

Стори 7.1 определяет переходы. Создание worktree относится к 0.2, проектные команды проверок — к 0.3, сессии Codex CLI и доставка контекста — к 3.1. Настройки отдельных проверок и матрица эскалации принадлежат эпику 2. Эпик 6 агрегирует данные, которые эпик 7 записывает по завершении запуска.

## Requirements

- **E07-REQ-01** — Composer shall use the initiative’s eight-phase order in the editor, saved configuration and executor.
- **E07-REQ-02** — Composer shall allow the user to disable each of the eight phases.
- **E07-REQ-03** — IF Build is disabled, THEN the executor shall skip Verify, Review and Approve regardless of preset settings.
- **E07-REQ-04** — WHEN Build runs for a decomposed task, the executor shall run enabled phases from Test-First through Review separately for each story.
- **E07-REQ-05** — WHEN all story cycles succeed and Approve applies, Composer shall request one acceptance decision for the entire task.
- **E07-REQ-06** — WHEN a phase finishes, the executor shall apply its configured output gate (Off, Agent, Human or Hybrid).
- **E07-REQ-07** — WHEN a Hybrid gate runs, Composer shall request human approval after agent acceptance.
- **E07-REQ-08** — IF an output gate rejects a phase result within its retry allowance, THEN the executor shall repeat that phase with the reviewer’s feedback.
- **E07-REQ-09** — IF Plan exhausts its retries after rejection, THEN Composer shall pause the task for human attention.
- **E07-REQ-10** — WHEN Plan pauses after the last rejection, Composer shall present the last reviewed plan with the reviewer’s comments.
- **E07-REQ-11** — IF an enabled test or lint command fails in Verify, THEN Composer shall block the transition to Review.
- **E07-REQ-12** — IF Verify fails or Review confirms a code defect, THEN the executor shall return the affected story to Build within its correction allowance.
- **E07-REQ-13** — IF the configured correction limit is exhausted, THEN Composer shall request human intervention according to the escalation settings.
- **E07-REQ-14** — WHEN the user requests Rework at Approve, Composer shall offer all stories or only stories that failed acceptance.
- **E07-REQ-15** — WHEN choosing a Rework destination, Composer shall offer only Enrich, Architect, Plan and Build phases enabled at launch.
- **E07-REQ-16** — WHEN Rework starts, the executor shall resume each returned story at its selected phase.
- **E07-REQ-17** — WHEN a run completes, Composer shall generate `summary_report.md` even if Approve was skipped.
- **E07-REQ-18** — WHEN a run completes, Composer shall record actual token usage and cost in SQLite by executed phase and agent.
- **E07-REQ-19** — WHEN tools measure code and branch coverage, Composer shall report the measured values.
- **E07-REQ-20** — Composer shall evaluate transitions independently of coverage percentages.
- **E07-REQ-21** — Composer shall use the Codex CLI model selected for the executor or reviewer when invoking that role.
- **E07-REQ-22** — Composer shall display the same phase map during configuration and execution.
- **E07-REQ-23** — Composer shall display enabled, inactive and executing phases with their output gates and retry paths.
- **E07-REQ-24** — IF Build is disabled, THEN the map shall display Verify, Review and Approve as inactive.
- **E07-REQ-25** — WHEN the user selects a phase, the inspector shall expose separate execution and output gate settings.
- **E07-REQ-26** — Composer shall offer available Codex CLI models separately for the executor and agent reviewers.
- **E07-REQ-27** — Composer shall store workflow configurations as JSON in SQLite.
- **E07-REQ-28** — Composer shall store each phase’s switch, phase settings and output gate under its entry in `phases`.
- **E07-REQ-29** — Composer shall store commit and reporting settings outside `phases`.
- **E07-REQ-30** — WHEN a saved workflow is reopened, Composer shall restore the configured phases, gates, selected models and completion settings.
- **E07-REQ-31** — WHEN Review evaluates a story, Composer shall require the configured number of consecutive clean reviews before the story passes.
- **E07-REQ-32** — WHEN a task completes with automatic commit enabled, Composer shall apply the configured commit and merge settings.
- **E07-REQ-33** — Composer shall expose phase-specific options and executor prompt editing in the inspector.
- **E07-REQ-34** — Composer shall expose reviewer selection, reviewer prompts, human intervention conditions and retry limits in the inspector’s gate settings.
- **E07-REQ-35** — WHEN the user accepts the paused plan, Composer shall continue the workflow using that version.
- **E07-REQ-36** — WHILE Plan awaits a human decision after exhausting retries, Composer shall allow the user to edit the plan.
- **E07-REQ-37** — WHILE Plan awaits a human decision after exhausting retries, Composer shall allow the user to increase the Plan review retry limit.
- **E07-REQ-38** — WHEN the user raises the limit and returns the plan, Composer shall send the plan and review comments to the agent for revision.
- **E07-REQ-39** — WHEN the user accepts a manually edited plan, Composer shall continue with that revision immediately.
- **E07-REQ-40** — WHEN the user submits a manually edited plan for review, Composer shall run the configured Plan output gate on that revision.

## Story Coverage Matrix

| Исходная стори | Требования эпика | Проверка владельца |
| --- | --- | --- |
| [7.1 — Исполнение фаз и проверок](tickets/story-исполнение-фаз.md) | E07-REQ-01, E07-REQ-03–21, E07-REQ-31–32, E07-REQ-35–40 | Проследить запуск без Build, отказ проверки, действия человека после паузы Plan, выборочный Rework и один общий Approve. |
| [7.2 — Карта и инспектор](tickets/story-карта-и-инспектор.md) | E07-REQ-01–02, E07-REQ-22–26, E07-REQ-33–34 | Изменить граф и параметры проверки, затем сопоставить карту с ходом запуска. |
| [7.3 — Сохранение конфигурации](tickets/story-сохранение-конфигурации.md) | E07-REQ-01, E07-REQ-27–30 | Сохранить воркфлоу, снова открыть его и выполнить с восстановленными параметрами. |

## Done when

Выключить Build, проверить неактивность Verify, Review и Approve в редакторе и при запуске. Для запуска Enrich и Plan открыть итоговый summary_report.md и проверить расход обеих фаз.

Если инструмент тестирования измерил покрытие, сравнить показатели кода и веток в итоговом отчёте с результатом инструмента.

В инспекторе фазы (7.2) выбрать доступную модель Codex CLI для исполнителя и, при включённой агентной проверке, для ревьюера. После сохранения и повторного открытия убедиться, что выбранные модели сохранены.

Для 7.2 задать проверку Plan в режиме Hybrid и выполнить маршрут Enrich → Plan. На карте видны текущая фаза, её проверяющие и ожидание решения человека после проверки агентом. Неактивные карточки совпадают с фазами, пропущенными исполнителем.

Для 7.3 сохранить этот же воркфлоу и заново открыть его из SQLite. Сопоставить конфигурацию до и после открытия: в `phases` восемь фаз в согласованном порядке, в Plan сохранились режим Hybrid, модели и лимит повторов. Коммит и отчёт находятся в настройках завершения. Выполнить восстановленный воркфлоу и сверить порядок вызовов с картой.

## Стори 7.1 — согласованные сценарии приёмки

### Запуск с Enrich и Plan

1. Взять пресет с включёнными Verify, Review и Approve. Оставить включёнными Enrich и Plan, выключить Architect, Test-First и Build. Исполнитель запускает Enrich, затем Plan. Ни один исполнитель или ревьюер пропущенной фазы не вызывается.
2. Для проверки выхода из Plan выбрать Hybrid. Агент получает результат плана первым. Если агент его принимает, запуск ждёт решения человека. После принятия плана человеком запуск завершается без отдельного запроса Approve.
3. Открыть `summary_report.md` и сопоставить расход в SQLite с данными исполнителей и ревьюера этого запуска. Расход Enrich и Plan различим по фазам, вызов ревьюера плана учтён в Plan. Пропущенным фазам расход не начислен.

### Задача с двумя стори и включённым Build

1. Подготовить задачу с двумя стори, включить Test-First, Build, Verify, Review и общий Approve. По вызовам исполнителя проверить, что у каждой стори своя сессия, обе работают в worktree этой задачи и каждая проходит включённые фазы в указанном порядке.
2. Первую стори успешно довести до конца Review. Во второй вернуть ненулевой код выхода тестов или линтера в Verify. Вторая стори возвращается в Build, её Review ещё не запущен. Запрос общей приёмки отсутствует. После исправления повторить Verify. Если команды успешны, переход в Review разрешён независимо от процента покрытия. Если инструмент измерил покрытие кода и веток, его значения совпадают с итоговым отчётом.
3. После успешного Review обеих стори проверить, что человек получил один запрос Approve по совокупному результату задачи. При принятии результата выполняются настроенные действия завершения и формируется отчёт.

### Проверки на выходе из фазы и повторы

Проверить режимы на одном маршруте Enrich → Plan → Build. В каждом прогоне менять только проверку выхода из Plan.

| Режим | Что проверить после подготовки плана |
| --- | --- |
| Off | Исполнитель переходит к Build сразу. |
| Agent | Назначенный агент получает план на проверку. После принятия плана начинается Build. |
| Human | Пользователь получает план на проверку. Пока он принимает решение, Build ожидает. |
| Hybrid | Первым план проверяет агент. После принятия агентом план получает человек. Build начинается после принятия человеком. |

Проверить три маршрута при замечаниях:

1. **Отклонён план.** Задать для Plan один повтор. Ревьюер указывает конкретное противоречие. Исполнитель повторяет Plan с этим замечанием и передаёт исправленную версию на проверку. Если ревьюер отклоняет и её, задача переходит на паузу. Проверить, что человек получил последнюю проверенную версию плана вместе с замечаниями ревьюера. До решения человека новых вызовов Plan или Build нет.
2. **Упали тесты в Verify.** Включить тесты и выключить проверку результата Verify агентом или человеком (Off). Ненулевой код выхода тестов всё равно возвращает стори в Build. Review ожидает успешного Verify. Если настроенный лимит исправлений исчерпан и тесты снова падают, исполнитель запрашивает вмешательство человека по правилам стори 2.6 «Матрица эскалации».
3. **Review обнаружил дефект в коде.** После успешного Verify ревьюеры подтверждают дефект. Стори возвращается в Build для исправления, затем снова проходит включённые Verify и Review. Проверить настройку «два чистых прогона подряд»: последовательность «чисто → подтверждённый дефект → чисто» ещё не завершает Review. Следующий чистый прогон завершает Review этой стори.

### Действия человека после исчерпания повторов Plan

Начать каждую проверку с одной и той же паузы. У Plan исчерпан лимит в один повтор, а у человека открыты последняя версия плана и замечания ревьюера.

| Выбор человека | Критерий приёмки |
| --- | --- |
| Принять план | На маршруте Enrich → Plan → Build исполнитель запускает Build с принятой версией плана. На маршруте Enrich → Plan запускается завершение с отчётом. |
| Изменить план и сразу принять | Исправить пункт, к которому относится замечание, и выбрать «Принять». На маршруте Plan → Build исполнитель сразу получает исправленный текст. На маршруте с последней фазой Plan начинается формирование отчёта. |
| Изменить план и отправить на проверку | Из той же паузы внести ту же правку и выбрать «Отправить на проверку». При настроенном Hybrid сначала агент получает исправленный текст. После его положительного заключения решение принимает человек. До успешного завершения проверки Build ожидает. |
| Увеличить лимит и вернуть агенту | Увеличить лимит с одного повтора до двух и вернуть план в работу. Агент получает план с замечаниями, вносит исправления и передаёт новую версию на настроенную проверку Plan. Если и этот повтор отклонён, задача снова переходит на паузу с новой версией и актуальными замечаниями. |

### Rework с общей приёмки

Подготовить задачу с двумя стори и включить все восемь фаз. Обе стори завершили Review. При проверке совокупного результата на Approve первая стори прошла приёмку, ко второй есть замечание.

| Действие пользователя на Approve | Наблюдаемый результат |
| --- | --- |
| Выбрать Rework → «Только не прошедшие проверку» и указать Plan для второй стори. | Первый вызов на доработку второй стори выполняет Plan. Первая стори сохраняет результат, её фазы повторно не запускаются. |
| Из тех же исходных условий выбрать Rework → «Все стори» и указать Build для обеих. | Обе стори возвращаются в работу с Build, включая первую, которая прошла приёмку. |

Повторить выборочный возврат для каждого допустимого этапа: Enrich, Architect, Plan и Build. В каждом случае первый вызов для возвращённой стори выполняет выбранную фазу. После успешного прохождения последующих включённых фаз всеми возвращёнными стори пользователь снова получает один запрос Approve по всей задаче.

Запустить ту же задачу с выключенным Architect и остальными включёнными фазами. На Approve проверить оба варианта Rework. В каждом варианте выбрать можно ровно три этапа: Enrich, Plan и Build. После выбора Plan первая выполненная фаза доработки — Plan.

## Notes

- Decision: 2026-12-09. Владелец утвердил 40 требований эпика 7 и оформление карточек 7.1–7.3. Карточки подготовлены к отдельному согласованию.
- Decision: 2026-12-09. Владелец утвердил карточки и порядок 7.1 → 7.2 → 7.3. Исполнитель предоставляет переходы и состояния карте, а сохранение и повторный запуск проверяются через инспектор. Старт реализации согласуется отдельно.

- Decision: 2026-12-09. После эпика 0 владелец выбрал для детализации эпик 7. Разбор начат со стори 7.1 на сценариях Enrich и Plan без Build и задачи с двумя стори при включённом Build.
- Decision: 2026-12-09. На общем Approve пользователь может отправить на Rework все стори задачи или только стори, не прошедшие проверку. Для возвращаемой стори пользователь выбирает этап начала доработки из Enrich, Architect, Plan и Build.
- Decision: 2026-12-09. В обоих вариантах Rework выбрать можно только те из четырёх этапов, которые были включены при запуске задачи.
- Decision: 2026-12-09. Если план отклонён и лимит автоматических повторов Plan исчерпан, Composer ставит задачу на паузу и передаёт человеку отклонённую версию плана с замечаниями ревьюера.
- Decision: 2026-12-09. После паузы Plan человек может принять план, изменить его самостоятельно либо увеличить лимит повторов проверки и вернуть план агенту на доработку.
- Decision: 2026-12-09. После ручной правки человек выбирает, сразу принять исправленную версию плана или передать её на настроенную проверку Plan.

## References

[Карта инициативы](../../initiative-workflow-composer.md) · [ТЗ](../../../../docs/workflow-composer-source.md) · [Уточнения](../../../notes/workflow-composer-source.md)
