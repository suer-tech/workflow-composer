---
title: "Движок планирования"
ticket: 2
status: built
route: full
covers: ["E02-REQ-03","E02-REQ-04","E02-REQ-05"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md", "_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md"]
---

# 2.2 — Движок планирования

## План участка настроек

1. Сверить значения и наблюдаемое поведение с [исходной карточкой](story-движок-планирования.md).
2. В `wf_composer/config.py` реализовать контракт. Сохранять одно из пяти значений движка в настройках Plan. Сверить принятый движок с инструкцией при диспетчеризации.
3. Проверить результат командой `python -m pytest -q tests/test_config_schema.py -k test_inspector_choices_survive_json_round_trip`.

## Доказательства и приёмка

Компонентная проверка `test_inspector_choices_survive_json_round_trip` прошла 9 декабря 2026 года. Результаты общего прогона приведены в [матрице](../../../../../docs/settings-schema-evidence.md).

Сквозной сценарий карточки для общей приёмки — артефакт Markdown и инструкции выбранного фреймворка.

## Повторная проверка участка

`test_inspector_choices_survive_json_round_trip` проверил все пять значений движка. `test_router_proposal_remains_editable_through_normal_launch` проверил выбор OpenSpec в Chromium, сохранение после перезагрузки и инструкцию `Planning engine: openspec` в фактическом запросе управляемому адаптеру.

## Свидетельства приёмки

- **INV-1.** Граф отображает восемь фаз в установленном порядке. Заводские конфигурации сохраняют порядок при сериализации, исполнитель проходит фазы в том же порядке. [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41) · [test_factory_routes](../../../../../tests/test_config_schema.py#L27) · [test_all_phases](../../../../../tests/test_pipeline_live_full.py#L18)
