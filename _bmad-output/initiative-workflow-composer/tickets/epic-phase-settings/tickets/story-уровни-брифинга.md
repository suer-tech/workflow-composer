---
id: 1
type: story
title: "Уровни брифинга"
parent: epic-phase-settings
covers: ["E02-REQ-01","E02-REQ-02"]
invariants: ["INV-1"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md"]
after: ["7.2"]
risk: medium
refined: true
---

# 2.1 — Уровни брифинга

Пользователь выбирает глубину интервью и того, кто отвечает на вопросы Enrich.

## Requirements

- **E02-REQ-01** — The Enrich inspector shall offer short, medium and edge-case interviews with the question ranges specified in the epic.
- **E02-REQ-02** — WHEN an interview starts, Enrich shall request answers from the configured human or AI panel.

## Invariants & Boundaries

- INV-1 — Единый порядок фаз.

## Verification

| Требования E02-REQ | Условия и действие | Наблюдаемый результат |
| --- | --- | --- |
| 01, 02 | Для одного запроса запустить короткий бриф с человеком и средний с AI-консилиумом. | В Enrich человек получает 1–3 вопроса в первом запуске, AI-консилиум получает 5–7 во втором. |
| 01, 02 | Выбрать глубокий бриф с двумя выявленными пограничными случаями. Закрыть только первый, затем второй. Повторить с другим респондентом. | После первого ответа интервью продолжается до разбора второго случая. Все вопросы получает выбранный респондент в Enrich. |

## References

[Требования эпика и сценарии приёмки](../epic-phase-settings.md) · [Инварианты инициативы](../../../initiative-workflow-composer.md#invariants) · [исполнение фаз](../../epic-pipeline/tickets/story-исполнение-фаз.md) · [карта и инспектор](../../epic-pipeline/tickets/story-карта-и-инспектор.md)

## Notes

Оценка риска — medium. Ошибочная настройка меняет объём брифа или направляет вопросы другому респонденту.
