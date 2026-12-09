---
title: "0.2 — Задача с промптом и изолированный Build"
type: feature
ticket: 2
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

**Traces:** ["E00-REQ-05", "E00-REQ-06", "E00-REQ-07", "E00-REQ-08", "E00-REQ-09", "E00-REQ-10", "E00-REQ-13"]

- **E00-REQ-05** — WHEN a user saves a task, Composer shall assign a unique project task ID in [PROJ_KEY]-[NUM]-[SLUG] format.
- **E00-REQ-06** — WHEN the user reopens a project, Composer shall expose each saved task with its original ID and prompt.
- **E00-REQ-07** — WHEN Build is enabled, Composer shall allocate a dedicated Git branch and worktree for the task.
- **E00-REQ-08** — Composer shall default the task base to the current project branch and accept another branch selected before Build.
- **E00-REQ-09** — IF Build requires a worktree in a project without Git, THEN Composer shall offer repository initialization before creating the worktree.
- **E00-REQ-10** — IF the repository has no commits at first Build, THEN Composer shall offer to create an empty initial commit.

- **E00-REQ-13** — WHEN Build starts, Composer shall use the task worktree as the executor’s working directory.

</frozen-after-approval>

## Tasks & Acceptance

В одной транзакции выделить номер и вставить задачу. Предлагать init и пустой корневой коммит раздельно. Передавать отдельный worktree исполнителю. Проверить конкуренцию, несколько баз и сохранность staged, unstaged и untracked файлов. Представитель владельца согласовал новый worktree на новый run_id и повторное использование снимка при возобновлении.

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

Итоговый прогон с WF_LIVE_PROJECTS=1 подтвердил два отдельных worktree для запусков Astra 9f24bb0ecda94efb88abfe0ce246b73a и eadce40f656f4742af02783d21d34ee4. В общей живой приёмке две стори одной задачи создали alpha.txt и beta.txt в общем worktree, а основной каталог остался без этих файлов. [Отчёт живой приёмки](../../../../../docs/live-acceptance.md).

E00-REQ-05–10 проверены с SQLite и настоящим Git. Конкурентные задачи получили отдельные номера и деревья; создание пустого корневого коммита оставило исходный индекс побайтно прежним. E00-REQ-13 проверен двумя одновременными Build с реальным Codex CLI gpt-6.2-astra: 995d699dcb9c49db9cc681dd43568e83 и 2a86e9002fda45bbbcab96e4ac2b6906 завершились и в implementation.md назвали собственные отдельные worktree. Воспроизведение: WF_LIVE_PROJECTS=1 и tests/test_projects_live.py. Отдельный сценарий записи tests/test_pipeline_live_stories.py остановился на отказе среды Codex при создании seed.txt, до Verify.

Итоговые прогоны 9 декабря: 28 профильных тестов с WF_LIVE_PROJECTS=1 и 31 тест интеграционного набора (14 подтестов) прошли.
