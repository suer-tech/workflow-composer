---
title: "Кастом (Конструктор)"
ticket: 4
status: in-review
route: full
covers: ["E01-REQ-21","E01-REQ-22","E01-REQ-23"]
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
