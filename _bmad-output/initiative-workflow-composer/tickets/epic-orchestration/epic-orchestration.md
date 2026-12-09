---
type: epic
title: "Эпик 3. Оркестрация, SQLite, Браузер и Аналитика"
parent: initiative-workflow-composer
covers: [CAP-3]
invariants: [INV-2, INV-3, INV-4]
refined: true
sources: ["_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "docs/workflow-composer-source.md", "_bmad-output/notes/workflow-composer-source.md"]
---

# Эпик 3. Оркестрация, SQLite, Браузер и Аналитика

## Outcome

Пользователь описывает эпики и стори задачи вручную либо поручает декомпозицию агенту. Первый исполнитель — Codex CLI. Для исполнения каждой стори используется отдельная сессия с контекстом проекта.

## Boundaries

Исходные стори этого эпика:

- **3.1** — Автонарезка и изолированные сессии

Подготовку worktree выполняет 0.2, правила переходов, общую приёмку и запись отчёта задаёт 7.1. События исполнения стори служат входом для канбана 5.1 и учёта вызовов 3.4.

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

## Invariants

- **INV-2** — IF Build is disabled, THEN the executor shall skip Verify, Review and Approve.
- **INV-3** — WHEN all story cycles finish successfully, the enabled Approve phase shall request one decision for the entire task.
- **INV-4** — WHEN only Enrich and Plan finish, the system shall produce `summary_report.md` and record token usage for each executed phase.

## Story coverage matrix

| Исходный ID из ТЗ | Адрес BMAD | Карточка | Проверяемые требования |
| --- | --- | --- | --- |
| **3.1** | 3.1 | [Автонарезка и изолированные сессии](tickets/story-автонарезка-и-изолированные-сессии.md) | E03-REQ-01 … E03-REQ-12 |

## Done when

Запустить фичу с двумя стори, проверить отдельные сессии и передачу context_pack.md. Получить один общий Approve после успешного завершения обеих стори, если согласование включено.

Проверить обе постановки задачи: в одной пользователь сам описывает эпик и его стори, в другой передаёт текстовый промпт агенту для декомпозиции.

При запуске через Codex CLI проверить, что идентификатор переданной модели совпадает с выбором в настройках соответствующей фазы или её проверки.

Первой стори поручить создать файл, второй — прочитать его. Сбой Verify второй стори вызывает её возврат в Build, после исправления и успешного Review обеих стори приходит один общий Approve (INV-3). При выключенном Build с сохранёнными переключателями Verify, Review и Approve ни одна из трёх фаз не выполняется (INV-2). При включённых только Enrich и Plan проверить `summary_report.md` и отдельную запись расхода по каждой выполненной фазе в SQLite (INV-4).

## Notes

- Decision: 2026-12-09. Независимый агент-представитель владельца согласовал требования эпика и карточку 3.1 «Автонарезка и изолированные сессии» с указанными зависимостями и сценариями приёмки.

- Decision: 2026-12-09. Как агентная нарезка сосуществует с ручной? Представитель владельца согласовал редактируемое предложение с явным принятием. Основание — оба способа описания в ТЗ и сохранение ручной работы при просмотре предложения.
- Decision: 2026-12-09. Как разделяются стори? Представитель владельца выбрал для v1 последовательные циклы в одном worktree задачи. Общие файлы передают изменения между отдельными сессиями. История диалога остаётся внутри сессии. Основание — 0.2 и 7.1.
- Decision: 2026-12-09. Что делать при недоступности пакета или модели? Представитель владельца выбрал остановку вызова с причиной и действием повтора для затронутой стори. Основание — обязательный контекст стори и выбор модели по роли.
- Decision: 2026-12-09. Точная зависимость 3.1 — подготовленный worktree и ID из 0.2, переходы и исполнение настроенного графа из 7.1. Для проверки вызовов передать выбранные ID моделей через конфигурацию фазы.

## References

[Карта инициативы](../../initiative-workflow-composer.md) · [ТЗ](../../../../docs/workflow-composer-source.md) · [Уточнения](../../../notes/workflow-composer-source.md)
