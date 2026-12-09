---
title: "5.1 — Канбан-доска и файловый обозреватель"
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
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-kanban/epic-kanban.md","docs/workflow-composer-source.md","_bmad-output/notes/workflow-composer-source.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md","_bmad-output/initiative-workflow-composer/tickets/epic-orchestration/epic-orchestration.md","_bmad-output/initiative-workflow-composer/tickets/epic-projects/epic-projects.md", "docs/implementation-architecture.md", "docs/integration-projects.md"]
---

<frozen-after-approval>

## Intent

**Traces:** ["E05-REQ-01","E05-REQ-02","E05-REQ-03","E05-REQ-04","E05-REQ-05","E05-REQ-06","E05-REQ-07","E05-REQ-08","E05-REQ-09","E05-REQ-10","E05-REQ-11"] ["INV-2","INV-3"]

- **E05-REQ-01** — The board shall present the seven workflow columns in the source order.
- **E05-REQ-02** — WHEN a user selects a project, the board shall show only tasks belonging to that project.
- **E05-REQ-03** — WHEN a run reports a phase transition, the task card shall show the actual phase of the current run.
- **E05-REQ-04** — WHILE a task awaits a human decision, the board shall place its card in Human Action Needed.
- **E05-REQ-05** — WHEN task completion is reported, the board shall place the task in Done.
- **E05-REQ-06** — WHEN a user opens a task with a worktree, the file browser shall display that worktree's file tree.
- **E05-REQ-07** — The task diff shall compare the current worktree with the base commit recorded at run start.
- **E05-REQ-08** — The task diff shall include uncommitted additions, edits and deletions.
- **E05-REQ-09** — IF a task lacks a worktree, THEN the file browser shall indicate that its worktree is unavailable.
- **E05-REQ-10** — IF a worktree matches its run base, THEN the file browser shall indicate an empty diff.
- **E05-REQ-11** — The board shall map reported task readiness and active phases to their designated workflow columns.

</frozen-after-approval>

## Tasks & Acceptance

Этот участок реализует E05-REQ-06–10 через task_tree, task_file и task_diff. Проверить изоляцию двух деревьев, пустой diff, новые и удалённые пути и сравнение с исходным SHA после продвижения базы. Колонки и события доски проверяются через Engine и HTTP при сквозной приёмке.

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

В итоговом прогоне test_board_projects_persisted_phase_events_and_decisions проверил отображение событий всех восьми фаз по колонкам. В Chrome test_project_filter_and_pinned_worktree_diff проверил выбор карточки и сравнение с исходным SHA.

В tests/test_projects_board.py проверены семь колонок, фильтрация проектов, две карточки с одноимённым файлом, выбор файла в Chrome и diff относительно SHA запуска после изменения основной ветки. Пройдены добавление, удаление, изменение, пустой diff и отсутствие дерева. tests/test_ui_monitor.py и tests/test_acceptance_flow.py проверили ожидание решения, восстановление после перезапуска и переход в Done.

Итоговые прогоны 9 декабря: 28 профильных тестов с WF_LIVE_PROJECTS=1 и 31 тест интеграционного набора (14 подтестов) прошли.
