---
title: "Кастом (Конструктор)"
ticket: 4
status: built
route: full
covers: ["E01-REQ-21","E01-REQ-22","E01-REQ-23"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md", "docs/workflow-composer-source.md", "_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md"]
---

# 1.4 — Кастом (Конструктор)

## План участка настроек

1. Сверить значения и наблюдаемое поведение с [исходной карточкой](story-custom.md).
2. В `wf_composer/settings.py` реализовать контракт. Изменять локальную копию графа. Сохранять скрытые параметры Verify, Review и Approve при переключении Build и отделять копию каждого шаблона от задач.
3. Проверить результат командой `python -m pytest -q tests/test_config_storage.py -k test_graph_survives_restart_and_each_task_gets_its_own_copy`.

## Доказательства и приёмка

Компонентная проверка `test_graph_survives_restart_and_each_task_gets_its_own_copy` прошла 9 декабря 2026 года. Результаты общего прогона приведены в [матрице](../../../../../docs/settings-schema-evidence.md).

Сквозной сценарий карточки для общей приёмки — редактирование и повторное применение именованного шаблона в инспекторе.

## Повторная проверка участка

`test_graph_template_is_independent_and_survives_reload` проверил независимость сохранённого шаблона через Chromium. `test_switching_build_preserves_hidden_review_and_approve` проверил восстановление индивидуальной модели судьи после выключения и включения Build.

## Свидетельства приёмки

- **INV-1.** Граф отображает восемь фаз в установленном порядке. Заводские конфигурации сохраняют порядок при сериализации, исполнитель проходит фазы в том же порядке. [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41) · [test_factory_routes](../../../../../tests/test_config_schema.py#L27) · [test_all_phases](../../../../../tests/test_pipeline_live_full.py#L18)
- **INV-2.** При выключенном Build сохранённая конфигурация исключает Verify, Review и Approve из маршрута. Карта показывает пропуск зависимых фаз. [test_switching_build_preserves_hidden_review_and_approve](../../../../../tests/test_config_schema.py#L60) · [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41)
