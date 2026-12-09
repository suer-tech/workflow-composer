---
epic: epic-phase-settings
date: 2026-12-09
criteria: declared
headless: true
---

# Ретроспектива — Эпик 2. Конструктор воркфлоу (Настройки шагов)

## Состав и доказательства при первой проверке

Таблица и первоначальный trace ниже отражают снимок, зафиксированный в `97ea0d7`.

Основание — [требования и Done when](epic-phase-settings.md), [реестр стори](tickets/tickets.toml) и планы ниже. Проверка истории ограничена коммитом `bcadc68`. Диапазоны содержат работу нескольких эпиков. В строках без действительной исходной ревизии сравнение по истории недоступно.

| ID из ТЗ | Адрес BMAD | Карточка и доказательства | Статус сборки | Диапазон Git |
| --- | --- | --- | --- | --- |
| 2.4 | 2.4 | [Тестирование и статический анализ](tickets/story-тестирование-и-статический-анализ.md) · [план](tickets/story-тестирование-и-статический-анализ-plan.md) | in-review | Исходная ревизия отсутствует |
| 2.5 | 2.5 | [Глубокое ревью и метрики качества](tickets/story-глубокое-ревью-и-метрики-качества.md) · [план](tickets/story-глубокое-ревью-и-метрики-качества-plan.md) | in-review | Исходная ревизия отсутствует |
| 2.6 | 2.6 | [Матрица эскалации](tickets/story-матрица-эскалации.md) · [план](tickets/story-матрица-эскалации-plan.md) | in-review | Исходная ревизия отсутствует |
| 2.1 | 2.1 | [Уровни брифинга](tickets/story-уровни-брифинга.md) · [план](tickets/story-уровни-брифинга-plan.md) | in-review | Исходная ревизия отсутствует |
| 2.2 | 2.2 | [Движок планирования](tickets/story-движок-планирования.md) · [план](tickets/story-движок-планирования-plan.md) | in-review | Исходная ревизия отсутствует |
| 2.3 | 2.3 | [Фаза System Design](tickets/story-system-design.md) · [план](tickets/story-system-design-plan.md) | in-review | Исходная ревизия отсутствует |
| 2.7 | 2.7 | [Редактор промптов и Автокоммит](tickets/story-редактор-промптов-и-автокоммит.md) · [план](tickets/story-редактор-промптов-и-автокоммит-plan.md) | in-review | Исходная ревизия отсутствует |
| 2.8 | 2.8 | [Автокоммит по результатам завершения задачи](tickets/story-автокоммит-по-результатам-завершения-задачи.md) · [план](tickets/story-автокоммит-по-результатам-завершения-задачи-plan.md) | built | c7f3847..bcadc68, 13 коммитов общего дерева |

Trace нашёл 61 требований и 0 без карточки. Объявленные инварианты: INV-1, INV-2, INV-3. Отдельных OKR: 0. Пропуски в ссылках планов: 2.4 — INV-1, INV-2; 2.4 — _bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md, _bmad-output/initiative-workflow-composer/initiative-workflow-composer.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md, _bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-project-tools.md, _bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-task-worktree.md; 2.5 — INV-1, INV-2, INV-3; 2.5 — _bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md, _bmad-output/initiative-workflow-composer/initiative-workflow-composer.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md, _bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-project-tools.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-сохранение-конфигурации.md; 2.6 — INV-1, INV-2, INV-3; 2.6 — _bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md, _bmad-output/initiative-workflow-composer/initiative-workflow-composer.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md; 2.1 — INV-1; 2.1 — _bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md, _bmad-output/initiative-workflow-composer/initiative-workflow-composer.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md; 2.2 — INV-1; 2.2 — _bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md, _bmad-output/initiative-workflow-composer/initiative-workflow-composer.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md; 2.3 — INV-1; 2.3 — _bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md, _bmad-output/initiative-workflow-composer/initiative-workflow-composer.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md, _bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-open-project.md; 2.7 — INV-1; 2.7 — _bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md, _bmad-output/initiative-workflow-composer/initiative-workflow-composer.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-сохранение-конфигурации.md. Отдельного журнала всех диалогов исполнителей в дереве эпика нет. Свидетельства живых запусков сохранены в планах и в [журнале приёмки](../../../../docs/live-acceptance.md).

## Проверка поведения

Исполнение от брифинга до доставки проверялось через общий движок. В материалах зафиксированы ручное редактирование Plan, лимит 10+3, два чистых ревью, общая эскалация по Core и контракту, выбор версий промптов и повтор доставки. Статический анализ и пассивное чтение локального HAR проверены раздельно. [test_pipeline_content.py](../../../../tests/test_pipeline_content.py) · [test_pipeline_engine.py](../../../../tests/test_pipeline_engine.py) · [test_pipeline_quality.py](../../../../tests/test_pipeline_quality.py) · [test_pipeline_hook.py](../../../../tests/test_pipeline_hook.py) · [test_pipeline_delivery.py](../../../../tests/test_pipeline_delivery.py)

## Наблюдения и решения

[Матрица реализации](../../../../docs/implementation-acceptance.md) связывает стори с проверками. Независимые сценарии и расхождения с требованиями собраны в [журнале представителя владельца](../../../../docs/owner-acceptance.md).

## Предыдущая ретроспектива

В начале одновременной проверки восьми эпиков в дереве отсутствовали ретроспективы предыдущего цикла.

## Действия

Результаты повторной проверки зафиксированы в решении ниже.

## Архитектурные решения

Отдельное решение ADR не предложено. Согласованные условия исполнения зафиксированы в карточках и [архитектурном контракте](../../../../docs/implementation-architecture.md).

## Вердикт приёмки

**Эпик принят.** Исходные ID стори — 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8. На доске закрыты все 8 из 8. Trace проверил 61 требований.

Test-First останавливается до Build при отсутствии исполняемых тестов или недействительном графе. Verify предлагает регистрацию рабочего статического анализатора JavaScript и запускает его после решения пользователя. Инструкция и модель Lead QA сохраняются после открытия редактора заново и передаются судье. Для пассивного HAR и Git pre-commit применены условия из [матрицы реализации](../../../../docs/implementation-acceptance.md). [test_retries_only_invalid_graph_or_missing_files_before_build](../../../../tests/test_pipeline_test_first.py#L61) · [test_verify_waits_for_registration_then_reports_the_scanner_signal](../../../../tests/test_pipeline_js.py#L94) · [test_router_proposal_remains_editable_through_normal_launch](../../../../tests/test_config_launch.py#L14)

Решение принято по поставке `f2af9159a608`. Изменения после первой проверки доступны в общем диапазоне `97ea0d7..f2af9159a608`. Результаты общего прогона и проверки установочного пакета приведены в [журнале представителя владельца](../../../../docs/owner-acceptance.md).

## Открытые вопросы и допущения

Эпик выбран по каталогу epic-phase-settings подтверждённой инициативы. Ретроспектива ведётся в headless-режиме по поручению владельца. Ссылки на тесты обозначают конкретные проверенные сценарии.
