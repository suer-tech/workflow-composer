---
title: "Глубокое ревью и метрики качества"
ticket: 5
status: built
route: full
covers: ["E02-REQ-20","E02-REQ-21","E02-REQ-22","E02-REQ-23","E02-REQ-24","E02-REQ-25","E02-REQ-26","E02-REQ-27","E02-REQ-28","E02-REQ-29","E02-REQ-30","E02-REQ-31","E02-REQ-51","E02-REQ-52","E02-REQ-53","E02-REQ-54","E02-REQ-55","E02-REQ-56","E02-REQ-57","E02-REQ-58","E02-REQ-59","E02-REQ-60","E02-REQ-61"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md", "_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md", "_bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-project-tools.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-сохранение-конфигурации.md"]
---

# 2.5 — Глубокое ревью и метрики качества

## План участка настроек

1. Сверить значения и наблюдаемое поведение с [исходной карточкой](story-глубокое-ревью-и-метрики-качества.md).
2. В `wf_composer/config.py` реализовать контракт. Хранить единственный триггер Review, четыре независимые роли и политику превышения. Валидировать границы четырёх порогов и число чистых прогонов.
3. Проверить результат командой `python -m pytest -q tests/test_config_schema.py -k test_invalid_values_rejected_even_when_phase_disabled`.

## Доказательства и приёмка

Компонентная проверка `test_invalid_values_rejected_even_when_phase_disabled` прошла 9 декабря 2026 года. Результаты общего прогона приведены в [матрице](../../../../../docs/settings-schema-evidence.md).

Сквозной сценарий карточки для общей приёмки — триггеры при запуске, реальные замеры и обнуление серии для затронутой стори.

## Повторная проверка участка

`test_invalid_values_rejected_even_when_phase_disabled` отклонил два одновременных триггера Review, нулевую серию, NaN, бесконечность, отрицательную сложность и дублирование свыше 100 %. `test_switching_build_preserves_hidden_review_and_approve` проверил сохранение индивидуальных моделей судей.

## Свидетельства приёмки

- **INV-1.** Граф отображает восемь фаз в установленном порядке. Заводские конфигурации сохраняют порядок при сериализации, исполнитель проходит фазы в том же порядке. [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41) · [test_factory_routes](../../../../../tests/test_config_schema.py#L27) · [test_all_phases](../../../../../tests/test_pipeline_live_full.py#L18)
- **INV-2.** При выключенном Build сохранённая конфигурация исключает Verify, Review и Approve из маршрута. Карта показывает пропуск зависимых фаз. [test_switching_build_preserves_hidden_review_and_approve](../../../../../tests/test_config_schema.py#L60) · [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41)
- **INV-3.** После двух стори и исправления второй общий запрос Approve привязан к задаче. Открытие сервера заново возвращает тот же запрос. [test_two_stories_one_retry_one_approval_after_restart](../../../../../tests/test_acceptance_flow.py#L178)
