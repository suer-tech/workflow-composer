---
title: "0.1 — Создание и открытие проекта"
type: feature
ticket: 1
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

**Traces:** ["E00-REQ-01", "E00-REQ-02", "E00-REQ-03", "E00-REQ-04"]

- **E00-REQ-01** — Composer shall initialize new and imported project folders with configuration, glossary.md and kb/ under .wf-composer/.
- **E00-REQ-02** — WHEN a project is reopened, Composer shall preserve its files and existing glossary entries.
- **E00-REQ-03** — IF the opened folder has no Git repository, THEN Composer shall offer Git initialization immediately.
- **E00-REQ-04** — IF the user declines Git initialization, THEN Composer shall open the project for writing.

</frozen-after-approval>

## Tasks & Acceptance

Открыть новый и существующий каталог через open_project, проверить собственный корень Git, создать отсутствующие компоненты, сохранить пользовательские файлы при повторном открытии. В тесте сравнить текст глоссария и идентификатор проекта после перезапуска Store.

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

При итоговом прогоне прошли проверки повторного импорта, согласия на Git, сохранения часового пояса, вложенных и недоступных каталогов.

E00-REQ-01–04 проверены в tests/test_projects.py и tests/test_ui_shell.py. В Chrome проект открыт после отказа от Git, созданы и восстановлены его настройки. Повторное открытие сохраняет глоссарий и идентификатор. Повреждённая или пропавшая рабочая папка не скрывает остальные проекты.

Итоговые прогоны 9 декабря: 28 профильных тестов с WF_LIVE_PROJECTS=1 и 31 тест интеграционного набора (14 подтестов) прошли.
