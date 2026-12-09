---
id: 4
source_id: "3.4"
type: story
title: "Дашборд токенов и отчетность"
parent: epic-usage
covers: ["E06-REQ-01","E06-REQ-02","E06-REQ-03","E06-REQ-04","E06-REQ-05","E06-REQ-06","E06-REQ-07","E06-REQ-08","E06-REQ-09","E06-REQ-10","E06-REQ-11","E06-REQ-12","E06-REQ-13"]
invariants: ["INV-4"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-usage/epic-usage.md","docs/workflow-composer-source.md","_bmad-output/notes/workflow-composer-source.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md","_bmad-output/initiative-workflow-composer/tickets/epic-orchestration/epic-orchestration.md"]
after: ["7.1","3.1"]
risk: medium
refined: true
---

# 3.4 — Дашборд токенов и отчетность

Исходный ID из ТЗ — **3.4**. Адрес карточки в BMAD — **6.4**.

Пользователь сверяет отдельно входные и выходные токены с расходами в долларах по агенту, стори, задаче, проекту и календарному периоду.

## Requirements

- **E06-REQ-01** — The dashboard shall show separate input and output token totals for each selected aggregation.
- **E06-REQ-02** — The dashboard shall group usage by agent, story, task, project and calendar period.
- **E06-REQ-03** — WHEN a phase has no story, the dashboard shall attribute its calls directly to the task once.
- **E06-REQ-04** — The dashboard shall count each distinct retry as a separate call.
- **E06-REQ-05** — The dashboard shall attribute reviewer usage to the reviewer who made the call.
- **E06-REQ-06** — IF the same usage event arrives again, THEN the dashboard shall preserve all aggregate totals.
- **E06-REQ-07** — The dashboard shall calculate each call's dollar cost using the model tariff effective on its call date.
- **E06-REQ-08** — IF a tariff is unavailable, THEN the dashboard shall mark the known dollar subtotal as incomplete.
- **E06-REQ-09** — IF a tariff is unavailable, THEN the dashboard shall include the call's actual token counts.
- **E06-REQ-10** — The dashboard shall assign each call to the calendar period containing its completion in the project time zone.
- **E06-REQ-11** — IF a project has no time zone, THEN the dashboard shall use the system time zone for period boundaries.
- **E06-REQ-12** — The dashboard shall aggregate usage by calendar day, Monday-based week and calendar month.
- **E06-REQ-13** — WHEN only Enrich and Plan finish, the dashboard shall reconcile task usage with the two recorded phase totals.

## Invariants & Boundaries

INV-4 — расход Enrich и Plan при выключенном Build. Эпик 6 агрегирует сохранённые записи. Формирование summary_report.md и запись первичного расхода по фазам принадлежат 7.1.

## Verification

| Требование | Вход или действие | Ожидаемый результат |
| --- | --- | --- |
| E06-REQ-01 | Передать одному агенту 100 входных и 40 выходных токенов, затем ещё 30 и 5. | Для выбранного агента показано 130 входных и 45 выходных. |
| E06-REQ-02 | Добавить по одной задаче в два проекта. В первой задаче дать двум стори разных агентов. | Каждый срез содержит только свои вызовы. Итог проекта совпадает с суммой его задач. |
| E06-REQ-03 | Записать общую фазу Enrich (10/4 токена) и по вызову в двух стори (3/1 и 5/2). | Задача показывает 18/7. Стори показывают 3/1 и 5/2, общая фаза — 10/4. |
| E06-REQ-04 | Добавить повтор Build той же стори с теми же числами 3/1. | Стори показывает 6/2, значение задачи выросло на 3/1. |
| E06-REQ-05 | В той же стори исполнитель использовал 6/2, ревьюер — 9/3. | В разрезе агентов отдельно видны 6/2 и 9/3. Стори показывает 15/5. |
| E06-REQ-06 | Дважды передать один идентификатор события ревьюера. | Входные, выходные и стоимость одинаковы после первой и второй доставки. |
| E06-REQ-07 | Два вызова по 1000/500 токенов. В первый день тариф за тысячу входных/выходных — $1/$2, во второй — $2/$4. | Стоимость вызовов $2 и $4, суммарно $6. Просмотр позже использует исторические тарифы. |
| E06-REQ-08 | Добавить к $6 вызов модели без тарифа с 12/8 токенов. | В затронутых итогах видны известные $6 и признак неполноты. Срез только с известными ценами остаётся полным. |
| E06-REQ-09 | Выбрать вызов модели без тарифа из предыдущего сценария. | Показаны 12 входных и 8 выходных. Эти токены входят в общий итог. |
| E06-REQ-10 | В поясе UTC+5 вызов начался 31 января в 23:59 и закончился 1 февраля в 00:01. Проверить день и месяц. | Расход виден 1 февраля и в феврале целиком. В январский итог он не входит. |
| E06-REQ-11 | Системный пояс UTC+5, проект без явно заданного пояса. Вызов завершён в 19:01 UTC. | Принадлежность дню совпадает с проектом UTC+5: местное время 00:01 следующих суток. |
| E06-REQ-12 | В одном проекте два вызова завершились в воскресенье 23:59 и понедельник 00:00 местного времени. | Дневные и недельные итоги разделены. Если оба дня в одном месяце, месячный итог включает оба вызова. |
| E06-REQ-13 | Запустить только Enrich (7/2) и Plan (11/4), обе записи без стори. Сопоставить SQLite, summary_report.md и дашборд. | У задачи 18/6, в проекте тот же прирост, стоимость равна сумме двух оценённых вызовов. Пропущенные фазы расхода не добавляют. |

[Эпик и сквозной сценарий](../epic-usage.md#done-when)
