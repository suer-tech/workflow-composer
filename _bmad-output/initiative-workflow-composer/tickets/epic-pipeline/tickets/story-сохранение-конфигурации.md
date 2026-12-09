---
id: 3
type: story
title: "Сохранение конфигурации"
parent: epic-pipeline
covers: ["E07-REQ-01","E07-REQ-27","E07-REQ-28","E07-REQ-29","E07-REQ-30"]
invariants: ["INV-1"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md","_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md","docs/workflow-composer-source.md","_bmad-output/notes/workflow-composer-source.md"]
after: [2]
risk: medium
refined: true
---

# 7.3 — Сохранение конфигурации

Пользователь сохраняет настроенный в инспекторе воркфлоу и после повторного открытия запускает его с теми же параметрами.

## Requirements

- **E07-REQ-01** — The stored configuration shall represent the eight phases in the initiative’s order.
- **E07-REQ-27** — WHEN the user saves a workflow, Composer shall write its JSON configuration to SQLite.
- **E07-REQ-28** — The saved JSON shall place each switch, phase-specific parameter and output gate under its corresponding entry in `phases`.
- **E07-REQ-29** — The saved JSON shall keep both commit and report settings outside `phases`.
- **E07-REQ-30** — WHEN the user reopens a workflow from SQLite, Composer shall restore the saved phase settings, switches, gates, role models and completion options.

## Invariants & Boundaries

- INV-1 — Восемь фаз в одном порядке

## Verification

| Требования E07-REQ | Как проверить | Ожидаемый результат |
| --- | --- | --- |
| 01, 27–29 | Включить Enrich и Plan, выключить Architect, Test-First и Build. Оставить включёнными Verify, Review и Approve. В Plan задать профильный параметр, проверку Hybrid, модели по ролям и лимит повторов. Зафиксировать значения и настройки завершения, сохранить и прочитать JSON из SQLite. | В `phases` восемь фаз в согласованном порядке. У каждой записаны заданный переключатель, профильные настройки и проверка. У Verify, Review и Approve сохранены включённые переключатели. Настройки коммита и отчёта находятся вне `phases`. |
| 30 | Закрыть редактор, заново открыть сохранённый воркфлоу, сверить параметры с исходными и запустить. | Значения инспектора и настроек завершения совпадают с исходными. При выключенном Build три зависимые фазы остаются неактивными. Выполняются Enrich и Plan. Вызовы исполнителя и ревьюера используют сохранённые модели. План получает сначала агент, после его принятия — человек. После решения о принятии появляется отчёт. |

## Notes

Предварительная оценка риска: medium. Потеря параметров при открытии меняет поведение следующего запуска.

[Требования эпика и согласованные сценарии](../epic-pipeline.md) · [Инварианты инициативы](../../../initiative-workflow-composer.md#invariants)
