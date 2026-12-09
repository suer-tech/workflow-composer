---
epic: epic-presets
date: 2026-12-09
criteria: declared
headless: true
---

# Ретроспектива — Эпик 1. Уровни воркфлоу (Пресеты и Авто-режим)

## Состав и доказательства

Основание — [требования и Done when](epic-presets.md), [реестр стори](tickets/tickets.toml) и планы ниже. Проверка истории ограничена коммитом `bcadc68`. Диапазоны содержат работу нескольких эпиков. В строках без действительной исходной ревизии сравнение по истории недоступно.

| ID из ТЗ | Адрес BMAD | Карточка и доказательства | Статус сборки | Диапазон Git |
| --- | --- | --- | --- | --- |
| 1.1 | 1.1 | [Легкий (Fast Track)](tickets/story-fast-track.md) · [план](tickets/story-fast-track-plan.md) | in-review | Исходная ревизия отсутствует |
| 1.2 | 1.2 | [Средний (Standard SDD)](tickets/story-standard-sdd.md) · [план](tickets/story-standard-sdd-plan.md) | in-review | Исходная ревизия отсутствует |
| 1.3 | 1.3 | [Сложный (Deep Engineering)](tickets/story-deep-engineering.md) · [план](tickets/story-deep-engineering-plan.md) | in-review | Исходная ревизия отсутствует |
| 1.4 | 1.4 | [Кастом (Конструктор)](tickets/story-custom.md) · [план](tickets/story-custom-plan.md) | in-review | Исходная ревизия отсутствует |
| 1.5 | 1.5 | [Авто (Router Agent)](tickets/story-router-agent.md) · [план](tickets/story-router-agent-plan.md) | in-review | ec6a1b0..bcadc68, 12 коммитов общего дерева |

Trace нашёл 27 требований и 0 без карточки. Объявленные инварианты: INV-1, INV-2. Отдельных OKR: 0. Пропуски в ссылках планов: 1.1 — INV-1, INV-2; 1.1 — _bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md, docs/workflow-composer-source.md, _bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md; 1.2 — INV-1, INV-2; 1.2 — _bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md, docs/workflow-composer-source.md, _bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md; 1.3 — INV-1, INV-2; 1.3 — _bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md, docs/workflow-composer-source.md, _bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md; 1.4 — INV-1, INV-2; 1.4 — _bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md, docs/workflow-composer-source.md, _bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md; 1.5 — E01-REQ-25, E01-REQ-26; 1.5 — _bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md, docs/workflow-composer-source.md, _bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md, _bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md. Отдельного журнала всех диалогов исполнителей в дереве эпика нет. Свидетельства живых запусков сохранены в планах и в [журнале приёмки](../../../../docs/live-acceptance.md).

## Проверка поведения

Fast пропускает Architect и Test-First. Standard и Deep выполняют выбранные проверки. У двух независимых запусков Standard и Deep отчёты показали 75/50% и 100/100% строк/ветвей соответственно. Для Router отдельно проверяется решение о предложенном режиме, включая отказ. [test_acceptance_presets.py](../../../../tests/test_acceptance_presets.py) · [test_config_storage.py](../../../../tests/test_config_storage.py)

## Наблюдения и решения

[Матрица реализации](../../../../docs/implementation-acceptance.md) связывает стори с проверками. Независимые сценарии и расхождения с требованиями собраны в [журнале представителя владельца](../../../../docs/owner-acceptance.md).

## Предыдущая ретроспектива

В начале одновременной проверки восьми эпиков в дереве отсутствовали ретроспективы предыдущего цикла.

## Действия

Ожидается сверка результатов общей регрессии с завершённой версией приложения.

## Архитектурные решения

Отдельное решение ADR не предложено. Согласованные условия исполнения зафиксированы в карточках и [архитектурном контракте](../../../../docs/implementation-architecture.md).

## Вердикт приёмки

Идёт проверка. Статус built на дату снимка: нет. Незавершённые карточки в порядке сборки: 1.1, 1.2, 1.3, 1.4, 1.5.

## Открытые вопросы и допущения

Эпик выбран по каталогу epic-presets подтверждённой инициативы. Ретроспектива ведётся в headless-режиме по поручению владельца. Ссылки на тесты обозначают конкретные проверенные сценарии. Общий результат публикуется после завершения проверки.
