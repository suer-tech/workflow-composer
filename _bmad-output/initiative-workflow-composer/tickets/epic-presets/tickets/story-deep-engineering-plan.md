---
title: "Сложный (Deep Engineering)"
ticket: 3
status: built
route: full
covers: ["E01-REQ-12","E01-REQ-13","E01-REQ-14","E01-REQ-15","E01-REQ-16","E01-REQ-17","E01-REQ-18","E01-REQ-19","E01-REQ-20"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md", "docs/workflow-composer-source.md", "_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md"]
---

# 1.3 — Сложный (Deep Engineering)

## План участка настроек

1. Сверить значения и наблюдаемое поведение с [исходной карточкой](story-deep-engineering.md).
2. В `wf_composer/config.py` реализовать контракт. Создать Deep с восемью фазами. Включить Mermaid, Hybrid Architect, TDD с CFG, расширенные проверки, четыре роли Review и условие DDD Core.
3. Проверить результат командой `python -m pytest -q tests/test_config_schema.py -k test_factory_routes`.

## Доказательства и приёмка

Компонентная проверка `test_factory_routes` прошла 9 декабря 2026 года. Результаты общего прогона приведены в [матрице](../../../../../docs/settings-schema-evidence.md).

Сквозной сценарий карточки для общей приёмки — обязательное решение Architect и общий Approve после последней стори с изменением Core.

## Повторная проверка участка

`test_factory_routes` проверил восемь доступных фаз Deep, обязательное решение человека у Hybrid Architect, Mermaid, CFG, набор проверок Verify и условие `ddd_core` у Approve.

## Свидетельства приёмки

- **INV-1.** Граф отображает восемь фаз в установленном порядке. Заводские конфигурации сохраняют порядок при сериализации, исполнитель проходит фазы в том же порядке. [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41) · [test_factory_routes](../../../../../tests/test_config_schema.py#L27) · [test_all_phases](../../../../../tests/test_pipeline_live_full.py#L18)
- **INV-2.** При выключенном Build сохранённая конфигурация исключает Verify, Review и Approve из маршрута. Карта показывает пропуск зависимых фаз. [test_switching_build_preserves_hidden_review_and_approve](../../../../../tests/test_config_schema.py#L60) · [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41)
