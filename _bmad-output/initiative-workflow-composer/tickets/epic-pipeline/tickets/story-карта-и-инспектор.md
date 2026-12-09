---
id: 2
type: story
title: "Карта и инспектор"
parent: epic-pipeline
covers: ["E07-REQ-01","E07-REQ-02","E07-REQ-22","E07-REQ-23","E07-REQ-24","E07-REQ-25","E07-REQ-26","E07-REQ-33","E07-REQ-34"]
invariants: ["INV-1","INV-2"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md","_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md","docs/workflow-composer-source.md","_bmad-output/notes/workflow-composer-source.md"]
after: [1]
risk: medium
refined: true
---

# 7.2 — Карта и инспектор

Пользователь настраивает фазы и проверки в инспекторе и видит на карте переходы исполнителя из 7.1. Настроенный в инспекторе воркфлоу можно передать на сохранение в 7.3.

## Requirements

- **E07-REQ-01** — The editor and run monitor shall display the eight phases in the initiative’s order.
- **E07-REQ-02** — The editor shall provide an on/off switch for every phase, including Build and Approve.
- **E07-REQ-22** — WHEN a run starts, Composer shall show its progress on the phase map used to configure it.
- **E07-REQ-23** — The map shall distinguish enabled, inactive and executing phases alongside their configured gates and retry paths.
- **E07-REQ-24** — IF the user switches Build off, THEN the map shall mark Verify, Review and Approve inactive even with their switches on.
- **E07-REQ-25** — WHEN the user opens a phase, the inspector shall present execution settings separately from output checks.
- **E07-REQ-26** — The inspector shall offer available Codex CLI models independently for the executor and each agent reviewer.
- **E07-REQ-33** — The phase settings tab shall let the user configure phase-specific options and the executor prompt.
- **E07-REQ-34** — The gate settings tab shall let the user configure reviewers, their prompts, human intervention conditions and retry limits.

## Invariants & Boundaries

- INV-1 — Восемь фаз в одном порядке
- INV-2 — Пропуск Verify, Review и Approve при выключенном Build

## Verification

| Требования E07-REQ | Как проверить | Ожидаемый результат |
| --- | --- | --- |
| 01–02, 22–24 | Включить все фазы. Поочерёдно выключать и снова включать каждую, сверяя карту. Затем выключить Build при включённых Verify, Review и Approve. | Каждая из восьми фаз отключается. Порядок карточек одинаков в редакторе и мониторе. При выключенном Build три зависимые фазы показаны неактивными и пропускаются при запуске. Подсветка совпадает с текущей фазой исполнителя. |
| 23, 25–26, 33–34 | Открыть Plan, задать профильный параметр и промпт исполнителя. В проверке выбрать Hybrid, ревьюера, его промпт, условие вызова человека и лимит повторов. | Инспектор разделяет параметры исполнителя и проверки. В обоих разделах выбираются доступные в окружении модели соответствующей роли. На карте Plan видны назначенный ревьюер и участие человека. |
| 22–23 | Отклонить план при разрешённом повторе. После следующей агентной проверки дождаться решения человека. | На той же карте видна петля возврата в Plan с лимитом повторов. Текущая фаза и ожидание решения соответствуют ходу исполнения. |
| 23 | При включённом Build отдельно вызвать сбой тестов в Verify и подтверждённый дефект в Review в пределах лимита исправлений. | На карте видны пути Verify → Build и Review → Build с настроенным лимитом. В каждом запуске подсвеченная фаза следует фактическому возврату в Build. |

## Notes

Предварительная оценка риска: medium. Расхождение карты с исполнением скрывает реальное состояние задачи.

[Требования эпика и согласованные сценарии](../epic-pipeline.md) · [Инварианты инициативы](../../../initiative-workflow-composer.md#invariants)

Описание карты, состояний и двух вкладок инспектора приведено в разделе «Стори 7.2» [исходного ТЗ](../../../../../docs/workflow-composer-source.md). Для числа и порядка карточек действует [согласованное уточнение](../../../../notes/workflow-composer-source.md#расхождения-в-исходнике).
