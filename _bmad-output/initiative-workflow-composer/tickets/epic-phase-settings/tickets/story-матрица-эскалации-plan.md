---
title: "Матрица эскалации"
ticket: 6
status: built
route: full
covers: ["E02-REQ-32","E02-REQ-33","E02-REQ-34","E02-REQ-35","E02-REQ-36","E02-REQ-37","E02-REQ-38","E02-REQ-39","E02-REQ-40","E02-REQ-41"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md", "_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md"]
---

# 2.6 — Матрица эскалации

## План участка настроек

1. Сверить значения и наблюдаемое поведение с [исходной карточкой](story-матрица-эскалации.md).
2. В `wf_composer/config.py` реализовать контракт. Сохранить лимит исправлений, включая ноль, состояние Architect и причины общей приёмки. Передать их в снимок запуска.
3. Проверить результат командой `python -m pytest -q tests/test_config_schema.py -k test_inspector_choices_survive_json_round_trip`.

## Доказательства и приёмка

Компонентная проверка `test_inspector_choices_survive_json_round_trip` прошла 9 декабря 2026 года. Результаты общего прогона приведены в [матрице](../../../../../docs/settings-schema-evidence.md).

Сквозной сценарий карточки для общей приёмки — пауза по лимиту и изменение запаса попыток, возврат к Architect, порядок общей приёмки.

## Повторная проверка участка

`test_inspector_choices_survive_json_round_trip` сохранил нулевой лимит исправлений и условие Approve по триггерам `security` или `contract`. `test_invalid_values_rejected_even_when_phase_disabled` отклонил отрицательный и булев лимиты.

## Свидетельства приёмки

- **INV-1.** Граф отображает восемь фаз в установленном порядке. Заводские конфигурации сохраняют порядок при сериализации, исполнитель проходит фазы в том же порядке. [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41) · [test_factory_routes](../../../../../tests/test_config_schema.py#L27) · [test_all_phases](../../../../../tests/test_pipeline_live_full.py#L18)
- **INV-2.** При выключенном Build сохранённая конфигурация исключает Verify, Review и Approve из маршрута. Карта показывает пропуск зависимых фаз. [test_switching_build_preserves_hidden_review_and_approve](../../../../../tests/test_config_schema.py#L60) · [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41)
- **INV-3.** После двух стори и исправления второй общий запрос Approve привязан к задаче. Открытие сервера заново возвращает тот же запрос. [test_two_stories_one_retry_one_approval_after_restart](../../../../../tests/test_acceptance_flow.py#L178)
