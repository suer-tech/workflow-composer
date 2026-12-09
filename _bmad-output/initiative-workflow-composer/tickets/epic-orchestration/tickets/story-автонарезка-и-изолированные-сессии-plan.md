---
title: "3.1 — Автонарезка и изолированные сессии"
type: feature
ticket: 1
created: '2026-12-09'
status: built
lenses_ran: [quick]
review: quick
review_source: pinned
route: full
route_source: auto
risk: high
baseline_revision: ec6a1b0f6bbb3c946664bebffd07c0176447152d
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-orchestration/epic-orchestration.md","docs/workflow-composer-source.md","_bmad-output/notes/workflow-composer-source.md","_bmad-output/initiative-workflow-composer/tickets/epic-projects/epic-projects.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md"]
---

<frozen-after-approval>

## Intent

3.1 — Автонарезка и изолированные сессии. Исполняемый граф в рабочем каталоге задачи с возобновляемыми решениями и журналом фактических вызовов. Применяется контракт docs/implementation-architecture.md. Приёмку общего приложения выполняет оркестратор.

## Acceptance criteria



- **E03-REQ-01** — Composer shall persist the user-authored epic and story hierarchy for a task.
- **E03-REQ-02** — WHEN the user requests decomposition, Composer shall present the agent’s proposed epic and story hierarchy for the task prompt.
- **E03-REQ-03** — Composer shall let the user edit the proposed hierarchy before acceptance.
- **E03-REQ-04** — WHILE the proposal awaits acceptance, Composer shall preserve the previously saved hierarchy.
- **E03-REQ-05** — WHEN the user accepts the proposal, Composer shall save the accepted revision as the task hierarchy.
- **E03-REQ-06** — WHEN Build is enabled, Composer shall run one story cycle at a time in the task worktree.
- **E03-REQ-07** — Composer shall start a separate Codex CLI session for each story.
- **E03-REQ-08** — Composer shall supply each story session with its assignment and the required project context_pack.md.
- **E03-REQ-09** — Composer shall dispatch each Codex CLI executor or reviewer call with the configured model for its role.
- **E03-REQ-10** — IF a required context pack or selected model is unavailable, THEN Composer shall pause the affected invocation with a specific reason.
- **E03-REQ-11** — WHEN a user retries the blocked story, Composer shall resume only that story after its prerequisites become available.
- **E03-REQ-12** — Composer shall associate each story execution event with its task, run and story.



</frozen-after-approval>

## Code Map

- wf_composer/pipeline.py — снимок, очередь фаз, решения, привязка стори, гейты, отчёт и доставка.
- wf_composer/codex.py — процессы Codex CLI, сессии, рабочий каталог и JSONL usage.
- wf_composer/phase_content.py и phase_quality.py — содержимое фазы и проверяемые артефакты.
- docs/integration-engine.md — соглашение для HTTP, аналитики и карты.

## Tasks & Acceptance

- [x] Сохранить очередь и событие атомарно в SQLite, различать повтор доставки и новое действие.
- [x] Запустить стори последовательно, отнести расход к фактическому вызову, восстановить состояние на паузе.
- [x] Подключить выходные гейты, выборочный возврат и публикацию отчёта после приёмки.
- [x] Проверить реальные процессы и изоляцию на временном проекте, смешанные режимы гейтов и повтор устаревших решений.

## Verification

python -m unittest discover -s tests -p 'test_pipeline*.py'

## Implementation Notes
9 декабря представитель владельца на GPT-6.2 Astra согласовал план и продолжение разработки. Особо проверяются сохранение прежней иерархии, редактура плана и выборочный возврат.

## Review Triage Log

- E07-REQ-31. Ранее отказ гейта Review оставлял предыдущий чистый результат в счётчике. Исправлен сброс серии у текущей стори. При требовании двух чистых ревью последовательность pass → reject → pass → pass допускает общий Approve только на четвёртой попытке. [Регрессия маршрута](../../../../../tests/test_pipeline_routes.py)
- Повторная подготовка инструмента Verify вызывала pip при наличии рабочего модуля в tools-venv. Перед установкой движок проверяет импорт в этом окружении. Тест устанавливает локальный wheel без индекса, удаляет wheel и проверяет повторное использование без вызова pip. [Регрессия окружения](../../../../../tests/test_pipeline_quality.py)
- Независимая повторная проверка обеих правок подтвердила закрытие находок. Необязательный turn_key сохраняет совместимость прямого вызова dispatch. Chromium подтвердил раздельный учёт двух судей и применение исторического тарифа. [Проверка панели](../../../../../tests/test_analytics_ui.py)

## Живые проверки во временных проектах

- Запуск восьми фаз 6e22cf5f3c094d5c8260ccf7737e5623 завершился на gpt-6.2-astra через реальный Codex exec. Проверены Enrich → Architect → Plan → Test-First → Build → Verify → Review → Approve, unittest, ревью Correctness и одно общее решение. В журнале 7 вызовов, 605 885 входных и 3 410 выходных токенов. [Проверка восьми фаз](../../../../../tests/test_pipeline_live_full.py)
- Выборочный Rework проверен в запусках ee0a7c4930d54824a2fd4dabdbd51318 и e9cac593c6d04d6187c549f37821fc4a. В последнем Build прошёл S1 → S2 → S2 в одном worktree. Сессии S1 и S2 различались, повтор S2 сохранил её сессию. Байты seed.txt сохранились, upper.txt содержал AURORA!, команда Verify прошла, общий Approve завершил задачу. В журнале 6 вызовов, 579 906 входных и 1 379 выходных токенов. [Проверка двух сессий](../../../../../tests/test_pipeline_live_stories.py)
- Планировочный запуск 9e58e95e7b32462c9d4c0a82156aaeb2 прошёл Enrich и Plan с Hybrid, повтором, ручным решением и итоговым отчётом за 5 вызовов. [Проверка планирования](../../../../../tests/test_pipeline_live.py)

Итоговый прогон pytest по всем test_pipeline*.py, test_acceptance_flow.py, test_analytics.py и test_analytics_ui.py — 81 тест и 22 подпроверки прошли. Три opt-in проверки реального CLI пропущены в этом прогоне, результаты их отдельных запусков приведены выше. Отдельный unittest discover — 63 теста, из них 3 пропущены, ошибок нет. Общая приёмка приложения остаётся у оркестратора.

## Повторная проверка общей приёмки, 9 декабря 2026

Обе стори A и B завершили Build до рекомендаций. Обоим судьям доступны результаты обеих стори. Первый судья вернул Reject, второй Pass. После перезапуска сохранилось одно решение accept/rework той же ревизии. SQLite подтвердила ровно два вызова с ожидаемыми моделями. Условный Approve без триггера пропустил судей и запрос человеку. Точечный модуль дал 7 passed. Совместный прогон движка, приёмки, аналитики и UI дал 113 passed, 4 skipped, 24 subtests passed. [Проверка общей приёмки](../../../../../tests/test_pipeline_owner_gates.py), [выборочный Rework](../../../../../tests/test_pipeline_routes.py).

## Свидетельства приёмки

- **INV-2.** При выключенном Build сохранённая конфигурация исключает Verify, Review и Approve из маршрута. Карта показывает пропуск зависимых фаз. [test_switching_build_preserves_hidden_review_and_approve](../../../../../tests/test_config_schema.py#L60) · [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41)
- **INV-3.** После двух стори и исправления второй общий запрос Approve привязан к задаче. Открытие сервера заново возвращает тот же запрос. [test_two_stories_one_retry_one_approval_after_restart](../../../../../tests/test_acceptance_flow.py#L178)
- **INV-4.** В запуске Enrich и Plan учёт фактических токенов в отчёте совпадает с данными дашборда. [test_enrich_plan_report_matches_dashboard](../../../../../tests/test_analytics_ui.py#L77)

Итоговый прогон восьми модулей на коде 758bfaa64ec009a6891c548b02d64d30a2bb9b69 дал 61 passed, 1 skipped, 12 subtests passed за 121,35 с. Проверены test_pipeline_js, test_pipeline_test_first, test_pipeline_owner_gates, test_pipeline_engine, test_pipeline_quality, test_acceptance_presets, test_ui_graph и test_ui_monitor. Пропущен opt-in запуск live-классификатора.
