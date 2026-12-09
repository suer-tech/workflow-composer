---
epic: epic-pipeline
date: 2026-12-09
criteria: declared
headless: true
---

# Ретроспектива — Эпик 7. Единый эталонный граф воркфлоу (Master Pipeline) и Конструктор

## Состав и доказательства при первой проверке

Таблица и первоначальный trace ниже отражают снимок, зафиксированный в `97ea0d7`.

Основание — [требования и Done when](epic-pipeline.md), [реестр стори](tickets/tickets.toml) и планы ниже. Проверка истории ограничена коммитом `bcadc68`. Диапазоны содержат работу нескольких эпиков. В строках без действительной исходной ревизии сравнение по истории недоступно.

| ID из ТЗ | Адрес BMAD | Карточка и доказательства | Статус сборки | Диапазон Git |
| --- | --- | --- | --- | --- |
| 7.1 | 7.1 | [Исполнение фаз](tickets/story-исполнение-фаз.md) · [план](tickets/story-исполнение-фаз-plan.md) | built | Git не разрешает ecce70f6 |
| 7.2 | 7.2 | [Карта и инспектор](tickets/story-карта-и-инспектор.md) · [план](tickets/story-карта-и-инспектор-plan.md) | in-review | ec6a1b0..bcadc68, 12 коммитов общего дерева |
| 7.3 | 7.3 | [Сохранение конфигурации](tickets/story-сохранение-конфигурации.md) · [план](tickets/story-сохранение-конфигурации-plan.md) | in-review | Исходная ревизия отсутствует |

Trace нашёл 40 требований и 0 без карточки. Объявленные инварианты: нет. Отдельных OKR: 0. Пропуски в ссылках планов: 7.1 — INV-1, INV-2, INV-3, INV-4; 7.3 — INV-1; 7.3 — _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md, _bmad-output/initiative-workflow-composer/initiative-workflow-composer.md, docs/workflow-composer-source.md, _bmad-output/notes/workflow-composer-source.md. Отдельного журнала всех диалогов исполнителей в дереве эпика нет. Свидетельства живых запусков сохранены в планах и в [журнале приёмки](../../../../docs/live-acceptance.md).

## Проверка поведения

Проверены два цикла стори и один общий Approve, сохранение отредактированного плана, повторное открытие из SQLite, выборочный Rework и реальные переходы карты в Chromium. Собственные файлы alpha и beta и расход Astra подтверждены живой приёмкой. [test_acceptance_flow.py](../../../../tests/test_acceptance_flow.py) · [test_pipeline_routes.py](../../../../tests/test_pipeline_routes.py) · [test_ui_transitions.py](../../../../tests/test_ui_transitions.py) · [test_ui_graph.py](../../../../tests/test_ui_graph.py) · [test_config_storage.py](../../../../tests/test_config_storage.py)

## Наблюдения и решения

[Матрица реализации](../../../../docs/implementation-acceptance.md) связывает стори с проверками. Независимые сценарии и расхождения с требованиями собраны в [журнале представителя владельца](../../../../docs/owner-acceptance.md).

## Предыдущая ретроспектива

В начале одновременной проверки восьми эпиков в дереве отсутствовали ретроспективы предыдущего цикла.

## Действия

Результаты повторной проверки зафиксированы в решении ниже.

## Архитектурные решения

Отдельное решение ADR не предложено. Согласованные условия исполнения зафиксированы в карточках и [архитектурном контракте](../../../../docs/implementation-architecture.md).

## Вердикт приёмки

**Эпик принят.** Исходные ID стори — 7.1, 7.2, 7.3. На доске закрыты все 3 из 3. Trace проверил 40 требований.

Чистый Hybrid Plan ждёт решения человека до Build. После отправки отредактированного плана на повторную проверку сохраняется принятая редакция. В общем Approve режимы Agent и Hybrid показывают заключения Pass и Reject с выбранными моделями до одного решения accept/rework. Повторное открытие возвращает тот же запрос. [test_clean_plan_waits_for_human_before_build](../../../../tests/test_pipeline_owner_gates.py#L15) · [test_exact_plan_edit_is_reviewed_after_rejection_and_restart](../../../../tests/test_pipeline_engine.py#L76) · [test_hybrid_combines_reject_and_pass_before_final_acceptance](../../../../tests/test_pipeline_owner_gates.py#L62) · [test_agent_combines_reject_and_pass_before_final_acceptance](../../../../tests/test_pipeline_owner_gates.py#L65) · [test_approve_explains_final_decision_and_advisory_judges](../../../../tests/test_ui_graph.py#L82)

Решение принято по поставке `f2af9159a608`. Изменения после первой проверки доступны в общем диапазоне `97ea0d7..f2af9159a608`. Исправленная исходная ревизия плана исполнения даёт диапазон `ec6a1b0f6bbb..f2af9159a608`. Результаты общего прогона и проверки установочного пакета приведены в [журнале представителя владельца](../../../../docs/owner-acceptance.md).

## Открытые вопросы и допущения

Эпик выбран по каталогу epic-pipeline подтверждённой инициативы. Ретроспектива ведётся в headless-режиме по поручению владельца. Ссылки на тесты обозначают конкретные проверенные сценарии.
