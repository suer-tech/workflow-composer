---
title: "Сохранение конфигурации"
ticket: 3
status: built
route: full
covers: ["E07-REQ-01","E07-REQ-27","E07-REQ-28","E07-REQ-29","E07-REQ-30"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md", "_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "docs/workflow-composer-source.md", "_bmad-output/notes/workflow-composer-source.md"]
---

# 7.3 — Сохранение конфигурации

## План участка настроек

1. Сверить значения и наблюдаемое поведение с [исходной карточкой](story-сохранение-конфигурации.md).
2. В `wf_composer/settings.py` реализовать контракт. Сохранить конфигурацию целиком в SQLite, восстановить после открытия нового соединения. Сверить две независимые задачи и шаблон с одинаковыми именами в разных проектах.
3. Проверить результат командой `python -m pytest -q tests/test_config_storage.py -k test_graph_survives_restart_and_each_task_gets_its_own_copy`.

## Доказательства и приёмка

Компонентная проверка `test_graph_survives_restart_and_each_task_gets_its_own_copy` прошла 9 декабря 2026 года. Результаты общего прогона приведены в [матрице](../../../../../docs/settings-schema-evidence.md).

Сквозной сценарий карточки для общей приёмки — перезагрузка редактора задачи с проверкой всех видимых значений.

## Повторная проверка участка

`test_graph_survives_restart_and_each_task_gets_its_own_copy` проверил независимость копий двух задач в SQLite. В Chromium `test_latest_edit_while_previous_save_in_flight` проверил сохранение последней правки при конкурирующих запросах.

## Свидетельства приёмки

- **INV-1.** Граф отображает восемь фаз в установленном порядке. Заводские конфигурации сохраняют порядок при сериализации, исполнитель проходит фазы в том же порядке. [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41) · [test_factory_routes](../../../../../tests/test_config_schema.py#L27) · [test_all_phases](../../../../../tests/test_pipeline_live_full.py#L18)
