---
title: "3.4 — Аналитика завершённых вызовов"
type: feature
ticket: 4
created: 2026-12-09
status: built
review: quick
review_source: pinned
baseline_revision: ec6a1b0f6bbb3c946664bebffd07c0176447152d
route: full
route_source: auto
risk: medium
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-usage/epic-usage.md","docs/workflow-composer-source.md","_bmad-output/notes/workflow-composer-source.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md","_bmad-output/initiative-workflow-composer/tickets/epic-orchestration/epic-orchestration.md", "docs/implementation-architecture.md", "docs/integration-engine.md"]
---

<frozen-after-approval>

## Intent

**Traces:** E06-REQ-01, E06-REQ-02, E06-REQ-03, E06-REQ-04, E06-REQ-05, E06-REQ-06, E06-REQ-07, E06-REQ-08, E06-REQ-09, E06-REQ-10, E06-REQ-11, E06-REQ-12, E06-REQ-13, INV-4.

Пользователь сверяет фактические токены, стоимость и состав неполной суммы непосредственно с журналом завершённых отправок Codex. Общие фазы принадлежат задаче.

**Always:** INV-4 — при запуске Enrich и Plan сервис и отчёт видят те же две записи.

## I/O & Edge-Case Matrix

| ID | Проверяемый результат |
| --- | --- |
| E06-REQ-01 | The dashboard shall show separate input and output token totals for each selected aggregation. |
| E06-REQ-02 | The dashboard shall group usage by agent, story, task, project and calendar period. |
| E06-REQ-03 | WHEN a phase has no story, the dashboard shall attribute its calls directly to the task once. |
| E06-REQ-04 | The dashboard shall count each distinct retry as a separate call. |
| E06-REQ-05 | The dashboard shall attribute reviewer usage to the reviewer who made the call. |
| E06-REQ-06 | IF the same usage event arrives again, THEN the dashboard shall preserve all aggregate totals. |
| E06-REQ-07 | The dashboard shall calculate each call's dollar cost using the model tariff effective on its call date. |
| E06-REQ-08 | IF a tariff is unavailable, THEN the dashboard shall mark the known dollar subtotal as incomplete. |
| E06-REQ-09 | IF a tariff is unavailable, THEN the dashboard shall include the call's actual token counts. |
| E06-REQ-10 | The dashboard shall assign each call to the calendar period containing its completion in the project time zone. |
| E06-REQ-11 | IF a project has no time zone, THEN the dashboard shall use the system time zone for period boundaries. |
| E06-REQ-12 | The dashboard shall aggregate usage by calendar day, Monday-based week and calendar month. |
| E06-REQ-13 | WHEN only Enrich and Plan finish, the dashboard shall reconcile task usage with the two recorded phase totals. |

Делегат согласовал отдельную цену кешированного ввода и признак неполноты, когда объём кеша неизвестен при разных ставках.

</frozen-after-approval>

## Code Map

- wf_composer/analytics.py читает calls из контракта движка и хранит исторические тарифы.
- docs/integration-analytics.md определяет публичный интерфейс общего приложения.
- tests/test_analytics.py проверяет суммы, повторную доставку, календарь и разделение проектов.

## Tasks & Acceptance

- [x] Опубликовать контракт и реализовать срезы по проекту, задаче, стори, роли, периоду и фазе.
- [x] Обработать недостающие данные независимо для каждого направления и применить тариф на момент завершения.
- [x] Проверить неизвестную цену, фактические нули, границы суток, недели, месяца, переход времени.
- [x] Проверить сервис с текущей схемой движка и передать результаты для сквозной приёмки.

## Implementation Notes

Девять автоматических тестов прошли на файловой SQLite с настоящими Store и engine_storage.SCHEMA. Повторы отправки имеют разные call_id. Повторное чтение суммы и дублирование ключа не меняют результата. На осеннем переходе DST в Нью-Йорке обе метки местных 01:30 попадают в один день. Для UTC+5 вызовы на границе июня разнесены по дням, неделям и месяцам. Для частично известных токенов, отдельного кешированного тарифа и отсутствующей цены проверены денежные строки.

Проверка INV-4 вызывает phase_delivery.report() с реальным журналом. Для Enrich 7/2 и Plan 11/4 в summary_report.md и API получены 18/6, $0.030. Запуск всей задачи через UI и решение по сквозной приёмке принадлежат общему прогону.

## Plan Change Log

## Review Triage Log

## Verification

python -m unittest discover -s tests -p test_analytics*.py -v




### Проверка исходной 3.4 через Chromium

В tests/test_analytics_ui.py два сценария работают через настоящий локальный HTTP-сервер и файловую SQLite. Первый отправляет два вызова через RunContext.dispatch с управляемым адаптером. Группы Security и Correctness раздельны. Вход 1000, из них 200 кешированы, выход 500 при тарифе 1 / 0.25 / 2 дают $1.85. Второй вызов без модели добавляет 12/8 и делает общий итог 1012/508 неполным. Ставки введены пользователем через форму и доступны после перезагрузки. В компонентном тесте Engine дважды открывает старую базу и сохраняет строки до миграции calls.agent.

Во втором сценарии пользователь запускает Enrich и Plan из конструктора, отвечает на вопрос и открывает отчёт. В SQLite остались две строки 7/2 и 11/4. В summary_report.md, срезе проекта и срезе задачи интерфейс показывает 18/6 и $0.030. Управляемый адаптер задаёт известный расход. Статус карточки до общей приёмки сохранён.

## Повторная проверка участка

`test_tariff_history_and_unknowns` и `test_cached_input_precision_and_partial_prices` проверили историю ставок, стоимость кешированных токенов и известный подытог. `test_fall_back_fold_and_spring_forward` проверил границы периода при переводе часов. В Chromium `test_enrich_plan_report_matches_dashboard` сопоставил журнал, отчёт и срезы панели для Enrich и Plan: 18 входных, 6 выходных и $0.030.

Проверка 3.4: при неизвестном общем входе, 6 кэшированных токенах и 2 выходных известная часть стоимости равна 0.0005338 USD. `cost_complete=false`.
