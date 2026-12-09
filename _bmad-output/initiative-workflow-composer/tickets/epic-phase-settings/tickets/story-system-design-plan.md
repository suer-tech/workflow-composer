---
title: "Фаза System Design"
ticket: 3
status: built
route: full
covers: ["E02-REQ-06","E02-REQ-07","E02-REQ-08"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md", "_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md", "_bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-open-project.md"]
---

# 2.3 — Фаза System Design

## План участка настроек

1. Сверить значения и наблюдаемое поведение с [исходной карточкой](story-system-design.md).
2. В `wf_composer/config.py` реализовать контракт. Хранить переключатель Mermaid и значения архитекторского gate для проверки проекта и обязательной остановки.
3. Проверить результат командой `python -m pytest -q tests/test_config_schema.py -k test_factory_routes`.

## Доказательства и приёмка

Компонентная проверка `test_factory_routes` прошла 9 декабря 2026 года. Результаты общего прогона приведены в [матрице](../../../../../docs/settings-schema-evidence.md).

Сквозной сценарий карточки для общей приёмки — содержимое диаграммы, правила проекта и переход после подписи.

## Повторная проверка участка

`test_factory_routes` проверил включённый Mermaid, Hybrid Architect и обязательность решения в Deep. `test_inspector_choices_survive_json_round_trip` проверил сохранение выбранной модели судьи Architect.

## Свидетельства приёмки

- **INV-1.** Граф отображает восемь фаз в установленном порядке. Заводские конфигурации сохраняют порядок при сериализации, исполнитель проходит фазы в том же порядке. [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41) · [test_factory_routes](../../../../../tests/test_config_schema.py#L27) · [test_all_phases](../../../../../tests/test_pipeline_live_full.py#L18)
