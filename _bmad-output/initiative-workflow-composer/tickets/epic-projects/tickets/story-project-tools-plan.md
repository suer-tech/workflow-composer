---
title: "0.3 — Реестр инструментов проекта"
type: feature
ticket: 3
created: '2026-12-09'
status: built
baseline_revision: 'c7f38478c8296982867728d16d305c84405906e3'
route: full
route_source: auto
risk: high
review: quick
review_source: pinned
lenses_ran: [quick]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-projects/epic-projects.md", "docs/workflow-composer-source.md", "_bmad-output/notes/workflow-composer-source.md", "docs/implementation-architecture.md", "docs/integration-projects.md"]
---

<frozen-after-approval>

## Intent

**Traces:** ["E00-REQ-11", "E00-REQ-12"]

- **E00-REQ-11** — Composer shall associate project languages with CLI commands for linting, tests, security analysis and complexity measurement.
- **E00-REQ-12** — WHEN the project is reopened, Composer shall restore that project’s configured CLI commands.

</frozen-after-approval>

## Tasks & Acceptance

Хранить argv как JSON по составному ключу проекта, языка и назначения. Проверить повторное открытие, независимое обновление команд и работу команд с аргументами в рабочей папке задачи.

## Code Map

- wf_composer/store.py — схема SQLite и независимые соединения.
- wf_composer/projects.py — проект, нумерация задач и реестр argv.
- wf_composer/git_ops.py — управление worktree, просмотр и поставка.
- docs/integration-projects.md — сигнатуры для HTTP и исполнителя.

## Verification

python -m unittest discover -s tests -p "test_projects*.py" -v

## Implementation Notes

Представитель владельца согласовал реализацию в пределах указанного участка. Состояние карточки и сквозное принятие приложения ведутся отдельно.

## Сквозная проверка от 9 декабря 2026

Итоговый прогон подтвердил раздельное хранение команд по проектам и языкам, восстановление после открытия базы и возврат фактического кода выхода из worktree.

E00-REQ-11–12 проверены после повторного открытия SQLite и через запуск Verify в worktree. В tests/test_projects.py команда возвратила ожидаемый exit 7. В tests/test_acceptance_flow.py реальная команда обнаружила ошибку и прошла после исправления стори; оба кода присутствуют в отчёте. В tests/test_ui_shell.py профиль восстановился после перезагрузки клиента.

Итоговые прогоны 9 декабря: 28 профильных тестов с WF_LIVE_PROJECTS=1 и 31 тест интеграционного набора (14 подтестов) прошли.
