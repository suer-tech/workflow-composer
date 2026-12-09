---
id: 2
type: story
title: "Движок планирования"
parent: epic-phase-settings
covers: ["E02-REQ-03","E02-REQ-04","E02-REQ-05"]
invariants: ["INV-1"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md"]
after: ["7.2"]
risk: medium
refined: true
---

# 2.2 — Движок планирования

Пользователь запускает Plan с простым планом Markdown или системными промптами одного из четырёх SDD-фреймворков.

## Requirements

- **E02-REQ-03** — The Plan inspector shall list Markdown, BMAD, OpenSpec, SpecKit and Superpowers.
- **E02-REQ-04** — WHEN Markdown is selected, the planner shall deliver the plan as `plan.md`.
- **E02-REQ-05** — WHEN a framework is selected, the Plan invocation shall include its system prompts.

## Invariants & Boundaries

- INV-1 — Единый порядок фаз.

## Verification

| Требования E02-REQ | Условия и действие | Наблюдаемый результат |
| --- | --- | --- |
| 03, 04 | В инспекторе выбрать простой Markdown и выполнить Plan. | Результат фазы — файл `plan.md`. |
| 03, 05 | Повторить один запрос с BMAD, OpenSpec, SpecKit и Superpowers. Сопоставить вызов Plan с промптом выбранного фреймворка. | Во всех четырёх запусках Plan получает системный промпт соответствующего фреймворка. |

## References

[Требования эпика и сценарии приёмки](../epic-phase-settings.md) · [Инварианты инициативы](../../../initiative-workflow-composer.md#invariants) · [исполнение фаз](../../epic-pipeline/tickets/story-исполнение-фаз.md) · [карта и инспектор](../../epic-pipeline/tickets/story-карта-и-инспектор.md)

## Notes

Оценка риска — medium. Неверный выбор движка меняет результат планирования.
