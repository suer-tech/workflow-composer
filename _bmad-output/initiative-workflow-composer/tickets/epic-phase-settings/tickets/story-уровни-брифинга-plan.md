---
title: "Уровни брифинга"
ticket: 1
status: built
route: full
covers: ["E02-REQ-01","E02-REQ-02"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md", "_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md"]
---

# 2.1 — Уровни брифинга

## План участка настроек

1. Сверить значения и наблюдаемое поведение с [исходной карточкой](story-уровни-брифинга.md).
2. В `wf_composer/config.py` реализовать контракт. Нормализовать short, medium и edge_cases независимо от выбранного респондента. Проверить каждую комбинацию human и ai_panel после сериализации.
3. Проверить результат командой `python -m pytest -q tests/test_config_schema.py -k test_inspector_choices_survive_json_round_trip`.

## Доказательства и приёмка

Компонентная проверка `test_inspector_choices_survive_json_round_trip` прошла 9 декабря 2026 года. Результаты общего прогона приведены в [матрице](../../../../../docs/settings-schema-evidence.md).

Сквозной сценарий карточки для общей приёмки — фактические диапазоны вопросов и доставка ответа каждого респондента.

## Повторная проверка участка

`test_inspector_choices_survive_json_round_trip` проверил сохранение трёх уровней глубины и обоих респондентов при каждом из пяти движков. В `test_router_proposal_remains_editable_through_normal_launch` введённый человеком ответ появился в отчёте.

## Свидетельства приёмки

- **INV-1.** Граф отображает восемь фаз в установленном порядке. Заводские конфигурации сохраняют порядок при сериализации, исполнитель проходит фазы в том же порядке. [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41) · [test_factory_routes](../../../../../tests/test_config_schema.py#L27) · [test_all_phases](../../../../../tests/test_pipeline_live_full.py#L18)
