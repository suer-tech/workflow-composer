---
title: "2.8 — Автокоммит по результатам завершения задачи"
type: feature
ticket: 8
created: '2026-12-09'
status: built
baseline_revision: 'c7f38478c8296982867728d16d305c84405906e3'
route: full
route_source: auto
risk: high
review: quick
review_source: pinned
lenses_ran: [quick]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md","_bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-task-worktree.md", "docs/implementation-architecture.md", "docs/integration-projects.md"]
---

<frozen-after-approval>

## Intent

**Traces:** ["E02-REQ-47","E02-REQ-48"] ["INV-1","INV-3"]

- **E02-REQ-47** — WHEN the task finishes successfully with automatic commit on, Composer shall commit its changes using the selected completion settings.
- **E02-REQ-48** — WHEN a task reaches completion with automatic commit off, Composer shall finish without creating an automatic commit.

</frozen-after-approval>

## Tasks & Acceptance

Завершить поставку через finish_delivery после разрешения Engine. При отключении автокоммита, Rework и отсутствии изменений проверить историю реального Git. При грязной базе приостановить доставку с сохранением индекса, файлов и коммита задачи, затем повторить доставку.

## Code Map

- wf_composer/store.py — схема SQLite и независимые соединения.
- wf_composer/projects.py — проект, нумерация задач и реестр argv.
- wf_composer/git_ops.py — управление worktree, просмотр и поставка.
- docs/integration-projects.md — сигнатуры для HTTP и исполнителя.

## Verification

python -m unittest discover -s tests -p "test_projects*.py" -v

## Implementation Notes

Представитель владельца согласовал реализацию в пределах указанного участка. Состояние карточки и сквозное принятие приложения ведутся отдельно.

## Review Triage Log

| Замечание Quick | Исправление и проверка |
|---|---|
| P1, `finish_delivery`. Если Git уже опубликовал коммит, а блокировка индекса прервала запись результата в SQLite, повтор терял SHA. | Ветка и ссылка поставки обновляются в одной транзакции `update-ref`. В `test_recover_published_commit_after_real_index_lock` повтор после снятия блокировки восстановил индекс и слил тот же коммит. |
| P1, `finish_delivery`. При замене отслеживаемого файла каталогом рекурсивное добавление захватывало игнорируемые файлы. | `update-index` получает точные имена файлов и отдельный список удалений. В `test_file_replaced_by_directory_does_not_commit_ignored_children` проверено содержимое поставленного дерева. |

## Сквозная проверка от 9 декабря 2026

Итоговый прогон подтвердил обе регрессии из журнала ревью и HTTP-сценарий Rework → Approve с единственным коммитом.

E02-REQ-47–48 проверены через HTTP, SQLite и Git. В tests/test_projects_delivery_http.py HEAD обоих деревьев сохранился на двух остановках Approve, включая возврат Rework. После принятия создан один коммит и слит в main; SHA, сообщение и содержимое сверены с Git и итоговым отчётом. В tests/test_acceptance_flow.py выключенный автокоммит оставил HEAD на исходном SHA при готовом отчёте. Для этих сценариев ответы агента контролировались тестовым адаптером. В tests/test_projects_git.py delivery_blocked оставил HEAD прежним, конфликт и грязное дерево сохранили данные.

Итоговые прогоны 9 декабря: 28 профильных тестов с WF_LIVE_PROJECTS=1 и 31 тест интеграционного набора (14 подтестов) прошли.
