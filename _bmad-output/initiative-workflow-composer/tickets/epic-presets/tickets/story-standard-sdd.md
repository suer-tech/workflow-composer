---
id: 2
type: story
title: "Средний (Standard SDD)"
parent: epic-presets
covers: ["E01-REQ-06","E01-REQ-07","E01-REQ-08","E01-REQ-09","E01-REQ-10","E01-REQ-11"]
invariants: [INV-1, INV-2]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md","docs/workflow-composer-source.md","_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md"]
after: [1,"2.1","2.2"]
risk: medium
refined: true
---

# 1.2 — Средний (Standard SDD)

Пользователь получает спецификацию с учётом существующего кода и проверяет реализацию тестами.

## Requirements

- **E01-REQ-06** — Standard SDD shall enable only Enrich, Plan, Build, Verify and Review.
- **E01-REQ-07** — Standard SDD shall select the five-to-seven-question brief.
- **E01-REQ-08** — Enrich shall supply code research findings to Plan through context_pack.md.
- **E01-REQ-09** — Standard SDD shall select BMAD as the default planning engine.
- **E01-REQ-10** — Standard SDD shall select post-code test generation in Verify.
- **E01-REQ-11** — Standard SDD shall select immediate Review with two consecutive clean runs.

## Verification

| Требование | Вход или действие | Ожидаемый результат |
| --- | --- | --- |
| E01-REQ-06 | Выбрать Standard из графа 7.3 с включённым Architect. | Активны пять указанных фаз, Test-First выключен. |
| E01-REQ-07 | Пройти интервью. | От пяти до семи вопросов. |
| E01-REQ-08 | Подготовить задачу с изменением существующего модуля. | Передать через context_pack.md известное ограничение модуля. Во входе Plan есть пакет, а полученный план учитывает ограничение. |
| E01-REQ-09 | Открыть новый Standard, затем выбрать OpenSpec перед запуском. | Изначально выбран BMAD. В изменённом запуске Plan использует OpenSpec. |
| E01-REQ-10 | Пройти Build и Verify для новой функции. | Тесты написаны после реализации и запущены вместе с проверкой линтера. |
| E01-REQ-11 | Завершить Verify и принять два чистых ревью. | Первый прогон оставляет стори в Review, второй завершает её цикл. |

## Invariants & Boundaries

INV-1 — порядок восьми фаз. INV-2 — пропуск Verify, Review и Approve при выключенном Build. Для каждого режима применяются [общие проверки эпика](../epic-presets.md#done-when).
