---
type: epic
title: "Эпик 6. Аналитика токенов"
parent: initiative-workflow-composer
covers: [CAP-6]
invariants: [INV-4]
refined: true
sources: ["_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "docs/workflow-composer-source.md", "_bmad-output/notes/workflow-composer-source.md"]
---

# Эпик 6. Аналитика токенов

## Outcome

Пользователь видит расход входных и выходных токенов и стоимость по агентам, стори, задачам, проектам и периодам.

## Boundaries

Исходные стори этого эпика:

- **3.4** — Дашборд токенов и отчетность

Эпик 6 агрегирует сохранённые записи. Формирование summary_report.md и запись первичного расхода по фазам принадлежат 7.1.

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


## Invariants

- **INV-4** — WHEN only Enrich and Plan finish, the system shall produce summary_report.md and record token usage for each executed phase.

## Story coverage matrix

| Исходный ID из ТЗ | Адрес BMAD | Карточка | Проверяемые требования | Зависимости BMAD |
| --- | --- | --- | --- | --- |
| **3.4** | 6.4 | [Дашборд токенов и отчетность](tickets/story-дашборд-токенов-и-отчетность.md) | E06-REQ-01 … E06-REQ-13 | 7.1, 3.1 |

7.1 сохраняет фактический расход по выполненным фазам и агентам в SQLite. 3.1 связывает вызовы исполнителя и ревьюера с задачей и конкретной стори.

## Notes

- Decision: 2026-12-09. Кому засчитать общую фазу или повтор? Агент-представитель владельца отнёс общие фазы без стори прямо к задаче один раз. Каждый реальный вызов, включая повтор и ревьюера, учитывается отдельно. Повторная доставка одного события итоги не меняет. Основание — раздельные сессии 3.1 и учёт фаз 7.1.
- Decision: 2026-12-09. Как учитывать стоимость и календарь? Агент-представитель владельца выбрал тариф на дату вызова, известный подытог с признаком неполноты при отсутствии цены и сохранение фактических токенов. Период определяется завершением вызова по часовому поясу проекта, по умолчанию системному. Календарная неделя начинается в понедельник. Основание — срезы и суммы стори 3.4.

- Decision: 2026-12-09. Агент-представитель владельца согласовал карточку 3.4, её зависимости и сценарии приёмки после независимой проверки.

## Done when

Сверить итог за период с расходом отдельных фаз, включая задачу с включёнными только Enrich и Plan.

Сверить общую фазу и две стори с повтором вызова, отдельным ревьюером, дублем события и отсутствующим тарифом. На границе воскресенья и понедельника сверить недельные итоги с завершёнными вызовами. Для запуска только Enrich и Plan сопоставить отчёт и данные SQLite.

## References

[Карта инициативы](../../initiative-workflow-composer.md) · [ТЗ](../../../../docs/workflow-composer-source.md) · [Уточнения](../../../notes/workflow-composer-source.md)
