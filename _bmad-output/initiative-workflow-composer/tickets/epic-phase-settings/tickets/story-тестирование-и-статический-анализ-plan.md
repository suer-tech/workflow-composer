---
title: "Тестирование и статический анализ"
ticket: 4
status: in-review
route: full
covers: ["E02-REQ-09","E02-REQ-10","E02-REQ-11","E02-REQ-12","E02-REQ-13","E02-REQ-14","E02-REQ-15","E02-REQ-16","E02-REQ-17","E02-REQ-18","E02-REQ-19","E02-REQ-49","E02-REQ-50"]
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
