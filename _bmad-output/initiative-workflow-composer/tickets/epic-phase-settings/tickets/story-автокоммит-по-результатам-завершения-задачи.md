---
id: 8
type: story
title: "Автокоммит по результатам завершения задачи"
parent: epic-phase-settings
covers: ["E02-REQ-47","E02-REQ-48"]
invariants: ["INV-1","INV-3"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md","_bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-task-worktree.md"]
after: [7,"0.2"]
risk: high
refined: true
---

# 2.8 — Автокоммит по результатам завершения задачи

Настройка из 2.7 определяет, создаст ли Composer автоматический коммит с изменениями завершённой задачи.

## Requirements

- **E02-REQ-47** — WHEN the task finishes successfully with automatic commit on, Composer shall commit its changes using the selected completion settings.
- **E02-REQ-48** — WHEN a task reaches completion with automatic commit off, Composer shall finish without creating an automatic commit.

## Invariants & Boundaries

- INV-1 — Единый порядок фаз.
- INV-3 — Одна общая приёмка по задаче.

## Verification

| Требования E02-REQ | Условия и действие | Наблюдаемый результат |
| --- | --- | --- |
| 47 | В worktree задачи изменить код в двух стори, включить автокоммит и общий Approve. Проверить историю Git после первой стори, во время ожидания и после принятия. | До принятия задачи автоматического коммита нет. После принятия история содержит автоматический коммит с изменениями задачи и сообщением из 2.7. |
| 48 | Выполнить тот же сценарий с выключенным автокоммитом. Сравнить историю Git и отчёт. | История не содержит автоматического коммита. Успешное завершение задачи формирует отчёт. |

## References

[Требования эпика и сценарии приёмки](../epic-phase-settings.md) · [Инварианты инициативы](../../../initiative-workflow-composer.md#invariants) · [исполнение фаз](../../epic-pipeline/tickets/story-исполнение-фаз.md) · [task worktree](../../epic-projects/tickets/story-task-worktree.md)

## Notes

Оценка риска — high. Преждевременный коммит фиксирует непринятые изменения. Дополнительно проверить историю Git после отправки задачи на Rework с общей приёмки.
