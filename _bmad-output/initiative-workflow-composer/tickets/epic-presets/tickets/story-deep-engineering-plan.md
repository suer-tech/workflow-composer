---
title: "Сложный (Deep Engineering)"
ticket: 3
status: in-review
route: full
covers: ["E01-REQ-12","E01-REQ-13","E01-REQ-14","E01-REQ-15","E01-REQ-16","E01-REQ-17","E01-REQ-18","E01-REQ-19","E01-REQ-20"]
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
