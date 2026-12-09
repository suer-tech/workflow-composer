---
title: "Легкий (Fast Track)"
ticket: 1
status: built
route: full
covers: ["E01-REQ-01","E01-REQ-02","E01-REQ-03","E01-REQ-04","E01-REQ-05"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md", "docs/workflow-composer-source.md", "_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md"]
---

# 1.1 — Легкий (Fast Track)

## План участка настроек

1. Сверить значения и наблюдаемое поведение с [исходной карточкой](story-fast-track.md).
2. В `wf_composer/config.py` реализовать контракт. Создать заводской Fast с активными Enrich, Plan, Build, Verify и Review. Задать short, plan.md, test/lint и два чистых прогона.
3. Проверить результат командой `python -m pytest -q tests/test_config_schema.py -k test_factory_routes`.

## Доказательства и приёмка

Компонентная проверка `test_factory_routes` прошла 9 декабря 2026 года. Результаты общего прогона приведены в [матрице](../../../../../docs/settings-schema-evidence.md).

Сквозной сценарий карточки для общей приёмки — обычный запуск Fast и последовательность вызовов.

## Повторная проверка участка

`test_factory_routes` сверил активные фазы Fast, движок `plan.md`, режим `short`, проверки `test` и `lint`, немедленный Review и серию из двух чистых прогонов.

## Свидетельства приёмки

- **INV-1.** Граф отображает восемь фаз в установленном порядке. Заводские конфигурации сохраняют порядок при сериализации, исполнитель проходит фазы в том же порядке. [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41) · [test_factory_routes](../../../../../tests/test_config_schema.py#L27) · [test_all_phases](../../../../../tests/test_pipeline_live_full.py#L18)
- **INV-2.** При выключенном Build сохранённая конфигурация исключает Verify, Review и Approve из маршрута. Карта показывает пропуск зависимых фаз. [test_switching_build_preserves_hidden_review_and_approve](../../../../../tests/test_config_schema.py#L60) · [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41)
