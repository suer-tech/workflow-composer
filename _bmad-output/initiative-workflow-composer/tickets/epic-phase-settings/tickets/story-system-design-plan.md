---
title: "Фаза System Design"
ticket: 3
status: in-review
route: full
covers: ["E02-REQ-06","E02-REQ-07","E02-REQ-08"]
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
