---
title: "Матрица эскалации"
ticket: 6
status: in-review
route: full
covers: ["E02-REQ-32","E02-REQ-33","E02-REQ-34","E02-REQ-35","E02-REQ-36","E02-REQ-37","E02-REQ-38","E02-REQ-39","E02-REQ-40","E02-REQ-41"]
---

# 2.6 — Матрица эскалации

## План участка настроек

1. Сверить значения и наблюдаемое поведение с [исходной карточкой](story-матрица-эскалации.md).
2. В `wf_composer/config.py` реализовать контракт. Сохранить лимит исправлений, включая ноль, состояние Architect и причины общей приёмки. Передать их в снимок запуска.
3. Проверить результат командой `python -m pytest -q tests/test_config_schema.py -k test_inspector_choices_survive_json_round_trip`.

## Доказательства и приёмка

Компонентная проверка `test_inspector_choices_survive_json_round_trip` прошла 9 декабря 2026 года. Результаты общего прогона приведены в [матрице](../../../../../docs/settings-schema-evidence.md).

Сквозной сценарий карточки для общей приёмки — пауза по лимиту и изменение запаса попыток, возврат к Architect, порядок общей приёмки.

## Повторная проверка участка

`test_inspector_choices_survive_json_round_trip` сохранил нулевой лимит исправлений и условие Approve по триггерам `security` или `contract`. `test_invalid_values_rejected_even_when_phase_disabled` отклонил отрицательный и булев лимиты.
