---
title: "Редактор промптов и Автокоммит"
ticket: 7
status: built
route: full
covers: ["E02-REQ-42","E02-REQ-43","E02-REQ-44","E02-REQ-45","E02-REQ-46"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md", "_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-сохранение-конфигурации.md"]
---

# 2.7 — Редактор промптов и Автокоммит

## План участка настроек

1. Сверить значения и наблюдаемое поведение с [исходной карточкой](story-редактор-промптов-и-автокоммит.md).
2. В `wf_composer/settings.py` реализовать контракт. Разделить записи промптов по проекту, фазе и роли. Выдавать версии транзакционно и закреплять версию в снимке. Сохранять переключатель автокоммита отдельно от отчёта.
3. Проверить результат командой `python -m pytest -q tests/test_config_storage.py -k test_concurrent_prompt_versions_survive_restart_and_are_scoped`.

## Доказательства и приёмка

Компонентная проверка `test_concurrent_prompt_versions_survive_restart_and_are_scoped` прошла 9 декабря 2026 года. Результаты общего прогона приведены в [матрице](../../../../../docs/settings-schema-evidence.md).

Сквозной сценарий карточки для общей приёмки — применение инструкции обеими ролями и сообщение Conventional Commits при завершении.

## Повторная проверка участка

`test_concurrent_prompt_versions_survive_restart_and_are_scoped` проверил конкурентное сохранение версий и чтение после перезапуска. В `test_router_proposal_remains_editable_through_normal_launch` инструкции и модели исполнителя и судьи из инспектора дошли до соответствующих вызовов управляемого адаптера.

Для E02-REQ-42–44 модуль `tests/test_config_storage.py` открыл прежнюю схему SQLite с историей двух проектов, перенёс версии и повторно открыл базу. Вызовы Plan получили инструкцию исполнителя, Security v2, Correctness v1 и общую инструкцию судьи v2. Обновление Security до v3 во время запуска стало доступно следующему снимку. Прошли четыре теста модуля и восемь вложенных проверок.

Через обычные элементы Chromium проверены сохранение и загрузка адресных инструкций, передача их в разные вызовы одного запуска и общий текст для судьи без собственной версии. Совместный прогон `tests/test_config_launch.py` и `tests/test_ui_graph.py` завершился семью успешными сценариями.

Повторная приёмочная проверка E02-REQ-42–44 воспроизводит имена `Lead QA` и `Lead-QA` в одном графе. После сохранения и перезагрузки инспектор и SQLite возвращают для каждого судьи версию 1 с его текстом. В журнале тестового адаптера вызов Lead QA содержит его собственную инструкцию и модель `plan-judge`; вызов Lead-QA получает свой текст. Проверено также имя `__proto__`. Миграция предыдущей схемы с ограничением на slug сохраняет две версии каждой исходной именованной инструкции в двух разных проектах.

## Свидетельства приёмки

- **INV-1.** Граф отображает восемь фаз в установленном порядке. Заводские конфигурации сохраняют порядок при сериализации, исполнитель проходит фазы в том же порядке. [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41) · [test_factory_routes](../../../../../tests/test_config_schema.py#L27) · [test_all_phases](../../../../../tests/test_pipeline_live_full.py#L18)
