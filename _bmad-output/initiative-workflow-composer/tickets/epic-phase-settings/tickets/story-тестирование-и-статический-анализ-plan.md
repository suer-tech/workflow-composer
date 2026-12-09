---
title: "Тестирование и статический анализ"
ticket: 4
status: built
route: full
covers: ["E02-REQ-09","E02-REQ-10","E02-REQ-11","E02-REQ-12","E02-REQ-13","E02-REQ-14","E02-REQ-15","E02-REQ-16","E02-REQ-17","E02-REQ-18","E02-REQ-19","E02-REQ-49","E02-REQ-50"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md", "_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md", "_bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-project-tools.md", "_bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-task-worktree.md"]
---

# 2.4 — Тестирование и статический анализ

## План участка настроек

1. Сверить значения и наблюдаемое поведение с [исходной карточкой](story-тестирование-и-статический-анализ.md).
2. В `wf_composer/config.py` реализовать контракт. Сохранять CFG, post_code, выбранные язык и назначения проверок. Ограничить значения проверок зарегистрированными назначениями.
3. Проверить результат командой `python -m pytest -q tests/test_config_schema.py -k test_inspector_choices_survive_json_round_trip`.

## Доказательства и приёмка

Компонентная проверка `test_inspector_choices_survive_json_round_trip` прошла 9 декабря 2026 года. Результаты общего прогона приведены в [матрице](../../../../../docs/settings-schema-evidence.md).

Сквозной сценарий карточки для общей приёмки — запуск зарегистрированных команд из worktree и фиксация фактических измерений.

## Повторная проверка участка

`test_factory_routes` проверил `post_code` для Standard и CFG, mutation, SAST и complexity для Deep. `test_invalid_values_rejected_even_when_phase_disabled` проверил отклонение повторяющегося `lint` и некорректного элемента списка проверок.

9 декабря 2026 года. Для E02-REQ-09 и E02-REQ-11 проверен переход Test-First → Build. Отказ сгенерировать CFG оставляет запуск в ожидании до записи графа. Пустой файл и текст отказа в файле теста также останавливают фазу. После перезапуска и Retry исполнитель создаёт тест, в отчёте появляется его путь и начинается Build. Отдельно проверены повреждённые рёбра CFG и запуск Test-First без Build в папке без Git, репозитории без первого коммита и подпапке другого репозитория. [Проверки Test-First](../../../../../tests/test_pipeline_test_first.py)

Для E02-REQ-50 независимый запуск `b72d67df9fb847fe91a5d31f8036511d` прошёл через временный Git, SQLite и локальный сканер. До подтверждения реестр команд был пуст. После регистрации Verify нашёл `tls-verification-disabled` в первой строке app.js. Сигнал открыл общий Approve по условию security, после принятия запуск завершился. Отдельно проверены отказ от регистрации, повторное использование команды и отсутствие исполнения анализируемого JavaScript. [Проверки Verify](../../../../../tests/test_pipeline_js.py)

## Свидетельства приёмки

- **INV-1.** Граф отображает восемь фаз в установленном порядке. Заводские конфигурации сохраняют порядок при сериализации, исполнитель проходит фазы в том же порядке. [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41) · [test_factory_routes](../../../../../tests/test_config_schema.py#L27) · [test_all_phases](../../../../../tests/test_pipeline_live_full.py#L18)
- **INV-2.** При выключенном Build сохранённая конфигурация исключает Verify, Review и Approve из маршрута. Карта показывает пропуск зависимых фаз. [test_switching_build_preserves_hidden_review_and_approve](../../../../../tests/test_config_schema.py#L60) · [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41)
