---
id: 1
source_id: "3.1"
type: story
title: "Автонарезка и изолированные сессии"
parent: epic-orchestration
covers: ["E03-REQ-01","E03-REQ-02","E03-REQ-03","E03-REQ-04","E03-REQ-05","E03-REQ-06","E03-REQ-07","E03-REQ-08","E03-REQ-09","E03-REQ-10","E03-REQ-11","E03-REQ-12"]
invariants: ["INV-2","INV-3","INV-4"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-orchestration/epic-orchestration.md","docs/workflow-composer-source.md","_bmad-output/notes/workflow-composer-source.md","_bmad-output/initiative-workflow-composer/tickets/epic-projects/epic-projects.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md"]
after: ["0.2","7.1"]
risk: high
refined: true
---

# 3.1 — Автонарезка и изолированные сессии

Исходный ID в ТЗ — **3.1**. Адрес карточки на доске BMAD — **3.1**.

Пользователь задаёт дерево эпиков и стори вручную или принимает отредактированную декомпозицию агента. Каждая стори исполняется в своей сессии Codex CLI в worktree задачи.

## Requirements

- **E03-REQ-01** — Composer shall persist the user-authored epic and story hierarchy for a task.
- **E03-REQ-02** — WHEN the user requests decomposition, Composer shall present the agent’s proposed epic and story hierarchy for the task prompt.
- **E03-REQ-03** — Composer shall let the user edit the proposed hierarchy before acceptance.
- **E03-REQ-04** — WHILE the proposal awaits acceptance, Composer shall preserve the previously saved hierarchy.
- **E03-REQ-05** — WHEN the user accepts the proposal, Composer shall save the accepted revision as the task hierarchy.
- **E03-REQ-06** — WHEN Build is enabled, Composer shall run one story cycle at a time in the task worktree.
- **E03-REQ-07** — Composer shall start a separate Codex CLI session for each story.
- **E03-REQ-08** — Composer shall supply each story session with its assignment and the required project context_pack.md.
- **E03-REQ-09** — Composer shall dispatch each Codex CLI executor or reviewer call with the configured model for its role.
- **E03-REQ-10** — IF a required context pack or selected model is unavailable, THEN Composer shall pause the affected invocation with a specific reason.
- **E03-REQ-11** — WHEN a user retries the blocked story, Composer shall resume only that story after its prerequisites become available.
- **E03-REQ-12** — Composer shall associate each story execution event with its task, run and story.

## Verification

| Требование | Как проверить | Ожидаемый результат |
| --- | --- | --- |
| E03-REQ-01 | Добавить эпик с двумя стори к задаче с промптом из 0.2 и открыть её повторно. | Сохранены описания и вложенность обеих стори в исходной задаче. |
| E03-REQ-02 | Для той же задачи поручить нарезку агенту. | Агент получает её промпт, его предложение можно осмотреть до принятия. |
| E03-REQ-03 | Переименовать одну предложенную стори и перенести её в другой предложенный эпик. | Предварительный вариант отражает обе правки. |
| E03-REQ-04 | Закрыть предложение без принятия и открыть задачу заново. | Действует прежнее ручное дерево. |
| E03-REQ-05 | Снова запросить нарезку, изменить предложенную стори и принять. | После открытия действует принятая редакция со сделанной вручную правкой. |
| E03-REQ-06 | В первой из двух стори задержать Verify и проверить активные сессии. | Вторая стори ожидает завершения цикла первой. Обе по очереди работают в worktree из 0.2. |
| E03-REQ-07 | Во время первой стори записать маркер в файл и другой маркер оставить только в диалоге. | У второй стори другой ID сессии. Она видит файл первой, а переданный контекст не содержит маркера диалога. |
| E03-REQ-08 | Подготовить пакет с правилом проекта и принять две стори с разными заданиями. | Обе сессии получают правило из пакета Code Researcher и текст именно своей стори. |
| E03-REQ-09 | Задать разные доступные модели исполнителя и агентного ревьюера в конфигурации фазы. | ID фактических вызовов совпадают с выбором для соответствующей роли. |
| E03-REQ-10 | Перед стартом второй стори поочерёдно убрать обязательный пакет и сделать выбранную модель недоступной. | Вызов не начался. Показаны отсутствующий пакет либо недоступная модель и действие повтора. |
| E03-REQ-11 | Восстановить пакет или доступ к модели и повторить запуск. | Продолжается вторая стори. Первая сохраняет результат и число вызовов. |
| E03-REQ-12 | Во второй стори получить сбой теста в Verify, затем завершить исправление и ревью. | События возврата в Build и последующего прохода привязаны к той же стори и запуску. Первая не перезапускалась. |

Первой стори поручить создать файл, второй — прочитать его. Сбой Verify второй стори вызывает её возврат в Build, после исправления и успешного Review обеих стори приходит один общий Approve (INV-3). При выключенном Build с сохранёнными переключателями Verify, Review и Approve ни одна из трёх фаз не выполняется (INV-2). При включённых только Enrich и Plan проверить `summary_report.md` и отдельную запись расхода по каждой выполненной фазе в SQLite (INV-4).

## Invariants & Boundaries

Подготовку worktree выполняет 0.2, правила переходов, общую приёмку и запись отчёта задаёт 7.1. События исполнения стори служат входом для канбана 5.1 и учёта вызовов 3.4.

## Notes

Риск — high. Перепутанные сессии могут внести изменения в другую задачу. Дополнительно запустить две задачи с одинаковыми названиями стори и сверить ID и worktree каждого вызова.

[Решения представителя владельца и сквозной сценарий](../epic-orchestration.md#notes) · [Исходное ТЗ](../../../../../docs/workflow-composer-source.md)
