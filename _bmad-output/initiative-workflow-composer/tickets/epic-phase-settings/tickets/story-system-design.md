---
id: 3
type: story
title: "Фаза System Design"
parent: epic-phase-settings
covers: ["E02-REQ-06","E02-REQ-07","E02-REQ-08"]
invariants: ["INV-1"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md","_bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-open-project.md"]
after: ["7.2","0.1"]
risk: medium
refined: true
---

# 2.3 — Фаза System Design

Пользователь получает архитектурную диаграмму, проверку проекта по архитектурной базе знаний и согласование дизайна выбранным способом.

## Requirements

- **E02-REQ-06** — WHEN the user enables diagram generation, Architect shall return a Mermaid diagram for the design.
- **E02-REQ-07** — WHEN the user assigns architectural review, the reviewer shall use the project’s architectural rules to evaluate the design.
- **E02-REQ-08** — WHEN human sign-off is mandatory, the executor shall advance only after the user accepts the design.

## Invariants & Boundaries

- INV-1 — Единый порядок фаз.

## Verification

| Требования E02-REQ | Условия и действие | Наблюдаемый результат |
| --- | --- | --- |
| 06, 07 | Включить Mermaid, настроить Agent и добавить в базу проекта проверяемое архитектурное правило. | Architect выдаёт диаграмму Mermaid. По замечаниям и входу ревьюера видно, что он проверил дизайн по правилу проекта. |
| 07, 08 | После положительного агентного ревью в Hybrid задержать решение человека, затем принять дизайн. Повторить в Agent с выключенным обязательным согласованием человеком. | В Hybrid при включённом обязательном согласовании следующая включённая фаза ждёт принятия человеком. В Agent успешного агентного ревью достаточно для перехода. |

## References

[Требования эпика и сценарии приёмки](../epic-phase-settings.md) · [Инварианты инициативы](../../../initiative-workflow-composer.md#invariants) · [исполнение фаз](../../epic-pipeline/tickets/story-исполнение-фаз.md) · [карта и инспектор](../../epic-pipeline/tickets/story-карта-и-инспектор.md) · [open project](../../epic-projects/tickets/story-open-project.md)

## Notes

Оценка риска — medium. Преждевременный выход из Architect передаёт в Plan непроверенный дизайн.
