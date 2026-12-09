---
title: "7.1 — Исполнение фаз"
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
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md","_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md","docs/workflow-composer-source.md","_bmad-output/notes/workflow-composer-source.md"]
---

<frozen-after-approval>

## Intent

7.1 — Исполнение фаз. Исполняемый граф в рабочем каталоге задачи с возобновляемыми решениями и журналом фактических вызовов. Применяется контракт docs/implementation-architecture.md. Приёмку общего приложения выполняет оркестратор.

## Acceptance criteria



- **E07-REQ-01** — The executor shall follow the initiative’s eight-phase order for enabled phases.
- **E07-REQ-03** — IF Build is off, THEN the executor shall omit Verify, Review and Approve even when the preset enables them.
- **E07-REQ-04** — WHEN Build runs for multiple stories, the executor shall apply the enabled Test-First through Review sequence to each story individually.
- **E07-REQ-05** — WHEN every story completes its enabled cycle successfully and Approve applies, the executor shall request one decision on the combined task result.
- **E07-REQ-06** — WHEN an enabled phase produces output, the executor shall route that output according to its Off, Agent, Human or Hybrid setting.
- **E07-REQ-07** — WHEN the agent accepts output in Hybrid mode, the executor shall present that output to the human reviewer.
- **E07-REQ-08** — IF a reviewer rejects output with retries available, THEN the executor shall give that feedback to the same phase on its next attempt.
- **E07-REQ-09** — IF the final Plan attempt is rejected, THEN the executor shall pause the task until a human decides how to proceed.
- **E07-REQ-10** — WHEN Plan enters that pause, Composer shall show the last rejected revision alongside the comments on it.
- **E07-REQ-11** — IF an enabled Verify test or linter exits unsuccessfully, THEN the executor shall withhold Review for that story.
- **E07-REQ-12** — IF Verify fails or Review confirms a defect within the correction allowance, THEN the executor shall send that story back to Build.
- **E07-REQ-13** — IF another correction would exceed the limit, THEN the executor shall request human intervention using the configured escalation rule.
- **E07-REQ-14** — WHEN the user requests Rework, Composer shall offer all stories or only the stories that failed acceptance.
- **E07-REQ-15** — WHEN the user chooses a return phase, Composer shall list only launch-enabled members of Enrich, Architect, Plan and Build.
- **E07-REQ-16** — WHEN a story returns from Approve, the executor shall start its rework at the phase chosen for that story.
- **E07-REQ-17** — WHEN a run completes, Composer shall produce `summary_report.md` even on the Enrich → Plan route.
- **E07-REQ-18** — WHEN a run finishes, Composer shall persist actual token counts and costs attributable to each executed phase and agent in SQLite.
- **E07-REQ-19** — WHEN coverage measurements exist, the report shall show the measured code and branch coverage values.
- **E07-REQ-20** — The executor shall make the same transition for identical check outcomes across different measured coverage percentages.
- **E07-REQ-21** — WHEN dispatching an executor or reviewer call, Composer shall pass the Codex CLI model ID configured for that role.
- **E07-REQ-31** — The executor shall pass a story through Review only after the configured number of consecutive clean reviews.
- **E07-REQ-32** — WHEN a task completes with automatic commit enabled, Composer shall deliver its changes according to the selected commit and merge options.
- **E07-REQ-35** — WHEN a human accepts the paused plan, the executor shall resume from that version at the next enabled phase or completion.
- **E07-REQ-36** — WHILE Plan is paused after its last rejection, Composer shall let the user revise the rejected text.
- **E07-REQ-37** — WHILE Plan is paused after its last rejection, Composer shall let the user raise its retry allowance.
- **E07-REQ-38** — WHEN the user returns Plan with a higher allowance, the executor shall give the agent the plan together with the review comments.
- **E07-REQ-39** — WHEN a human directly accepts an edited plan, the executor shall resume immediately using the edited text.
- **E07-REQ-40** — WHEN a human requests review of a manual edit, the configured Plan gate shall receive that exact revision.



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

## Повторная проверка четырёх маршрутов, 9 декабря 2026

- E07-REQ-05–08/34/40. Hybrid Plan после чистого Pass ждёт человека, включая edit_review. В применимом Approve режимы Human и Off сразу открывают общую приёмку, Agent и Hybrid сначала собирают Pass/Reject, модель и обоснование каждого судьи. Перезапуск сохраняет то же ожидание. Если условие не сработало, пропускаются и судьи, и приёмка. [Тесты движка](../../../../../tests/test_pipeline_owner_gates.py), [инспектор](../../../../../tests/test_ui_graph.py), [отображение рекомендаций](../../../../../tests/test_ui_monitor.py).
- E02-REQ-09/11/50. Test-First проверяет связные переходы CFG и наблюдаемые тестовые файлы. Отказ переводит его в operation_failed даже при Off. Retry после перезапуска сохраняет удавшийся шаг. Для Verify при пустом реестре предлагается локальный сканер JS. Независимый запуск b72d67df9fb847fe91a5d31f8036511d с пустой SQLite после регистрации нашёл отключение проверки TLS в app.js:1, вызвал Approve по security и завершился после accept. [Test-First](../../../../../tests/test_pipeline_test_first.py), [JavaScript](../../../../../tests/test_pipeline_js.py).
- На промежуточном снимке pytest по test_pipeline*.py, acceptance_flow, acceptance_presets, analytics, analytics_ui, ui_graph, ui_transitions и ui_monitor дал 113 passed, 4 skipped, 24 subtests passed. Четыре пропуска — опциональные live CLI. Итоговые доработки проверены отдельно.

## Свидетельства приёмки

- **INV-1.** Граф отображает восемь фаз в установленном порядке. Заводские конфигурации сохраняют порядок при сериализации, исполнитель проходит фазы в том же порядке. [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41) · [test_factory_routes](../../../../../tests/test_config_schema.py#L27) · [test_all_phases](../../../../../tests/test_pipeline_live_full.py#L18)
- **INV-2.** При выключенном Build сохранённая конфигурация исключает Verify, Review и Approve из маршрута. Карта показывает пропуск зависимых фаз. [test_switching_build_preserves_hidden_review_and_approve](../../../../../tests/test_config_schema.py#L60) · [test_graph_build_dependencies_and_gate_role_settings](../../../../../tests/test_ui_graph.py#L41)
- **INV-3.** После двух стори и исправления второй общий запрос Approve привязан к задаче. Открытие сервера заново возвращает тот же запрос. [test_two_stories_one_retry_one_approval_after_restart](../../../../../tests/test_acceptance_flow.py#L178)
- **INV-4.** В запуске Enrich и Plan учёт фактических токенов в отчёте совпадает с данными дашборда. [test_enrich_plan_report_matches_dashboard](../../../../../tests/test_analytics_ui.py#L77)

Итоговый прогон восьми модулей на коде 758bfaa64ec009a6891c548b02d64d30a2bb9b69 дал 61 passed, 1 skipped, 12 subtests passed за 121,35 с. Проверены test_pipeline_js, test_pipeline_test_first, test_pipeline_owner_gates, test_pipeline_engine, test_pipeline_quality, test_acceptance_presets, test_ui_graph и test_ui_monitor. Пропущен opt-in запуск live-классификатора.
