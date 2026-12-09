---
id: 2
type: story
title: "Задача с промптом и изолированный Build"
parent: epic-projects
covers: ["E00-REQ-05", "E00-REQ-06", "E00-REQ-07", "E00-REQ-08", "E00-REQ-09", "E00-REQ-10", "E00-REQ-13"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-projects/epic-projects.md", "docs/workflow-composer-source.md", "_bmad-output/notes/workflow-composer-source.md"]
after: [1]
refined: true
---

# 0.2 — Задача с промптом и изолированный Build

Пользователь сохраняет задачу с промптом и ID. При включённом Build Composer подготавливает отдельную ветку и рабочую папку для этой задачи.

## Requirements

- **E00-REQ-05** — WHEN a user saves a task, Composer shall assign a unique project task ID in [PROJ_KEY]-[NUM]-[SLUG] format.
- **E00-REQ-06** — WHEN the user reopens a project, Composer shall expose each saved task with its original ID and prompt.
- **E00-REQ-07** — WHEN Build is enabled, Composer shall allocate a dedicated Git branch and worktree for the task.
- **E00-REQ-08** — Composer shall default the task base to the current project branch and accept another branch selected before Build.
- **E00-REQ-09** — IF Build requires a worktree in a project without Git, THEN Composer shall offer repository initialization before creating the worktree.
- **E00-REQ-10** — IF the repository has no commits at first Build, THEN Composer shall offer to create an empty initial commit.

- **E00-REQ-13** — WHEN Build starts, Composer shall use the task worktree as the executor’s working directory.

## Verification

| Требование | Как проверить | Ожидаемый результат |
| --- | --- | --- |
| E00-REQ-05 | Сохранить две задачи в одном проекте, в том числе с одинаковым текстом. | Задачи получили разные ID заданного формата. |
| E00-REQ-06 | Закрыть и открыть проект, выбрать каждую задачу по ID. | Показан сохранённый текст каждой задачи. |
| E00-REQ-07 | Запустить первую задачу с Build, затем, пока она выполняется, вторую. Изменить отслеживаемый файл в первом worktree. | Даже у первой задачи своя рабочая папка. Файл второй задачи и файл основной папки сохранили прежнее содержимое. |
| E00-REQ-08 | Запустить две задачи от веток с различными последними коммитами: первую с предвыбранной веткой, вторую с другой. | До изменений HEAD каждого worktree совпадает с исходным коммитом выбранной для него ветки. |
| E00-REQ-09 | Открыть папку без Git, отказаться от инициализации, сохранить промпт и выбрать Build. | При запуске Composer снова предлагает инициализировать репозиторий. |
| E00-REQ-10 | В репозитории без коммитов подготовить один файл к коммиту, другой оставить неподготовленным. При первом Build согласиться на пустой коммит. | Дерево начального коммита пусто. Оба файла и состояние индекса сохранены. Ветка задачи начинается от созданного коммита. |
| E00-REQ-13 | В двух запусках использовать тестовый исполнитель, записывающий свою текущую папку. | В каждом запуске указан worktree соответствующей задачи. При интеграции с 3.1 проверить этот же сценарий с Codex CLI. |

[Эпик и согласованные сценарии](../epic-projects.md)
