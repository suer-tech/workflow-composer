---
type: epic
title: "Эпик 0. Управление проектами и изоляция"
parent: initiative-workflow-composer
covers: [CAP-0]
invariants: []
refined: true
sources: ["_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "docs/workflow-composer-source.md", "_bmad-output/notes/workflow-composer-source.md"]
---

# Эпик 0. Управление проектами и изоляция

## Outcome

Пользователь создаёт или открывает проект, добавляет в него задачи с текстовыми промптами, назначает команды проверки и запускает каждую задачу с включённым Build в отдельном Git worktree.

## Boundaries

Исходные стори этого эпика:

- **0.1** — Инициализация проекта
- **0.2** — Уникальный нейминг и Git Worktrees
- **0.3** — Реестр инструментов проекта

## Requirements

- **E00-REQ-01** — Composer shall initialize new and imported project folders with configuration, glossary.md and kb/ under .wf-composer/.
- **E00-REQ-02** — WHEN a project is reopened, Composer shall preserve its files and existing glossary entries.
- **E00-REQ-03** — IF the opened folder has no Git repository, THEN Composer shall offer Git initialization immediately.
- **E00-REQ-04** — IF the user declines Git initialization, THEN Composer shall open the project for writing.
- **E00-REQ-05** — WHEN a user saves a task, Composer shall assign a unique project task ID in [PROJ_KEY]-[NUM]-[SLUG] format.
- **E00-REQ-06** — WHEN the user reopens a project, Composer shall expose each saved task with its original ID and prompt.
- **E00-REQ-07** — WHEN Build is enabled, Composer shall allocate a dedicated Git branch and worktree for the task.
- **E00-REQ-08** — Composer shall default the task base to the current project branch and accept another branch selected before Build.
- **E00-REQ-09** — IF Build requires a worktree in a project without Git, THEN Composer shall offer repository initialization before creating the worktree.
- **E00-REQ-10** — IF the repository has no commits at first Build, THEN Composer shall offer to create an empty initial commit.
- **E00-REQ-11** — Composer shall associate project languages with CLI commands for linting, tests, security analysis and complexity measurement.
- **E00-REQ-12** — WHEN the project is reopened, Composer shall restore that project’s configured CLI commands.

- **E00-REQ-13** — WHEN Build starts, Composer shall use the task worktree as the executor’s working directory.

## Story Coverage Matrix

| Стори | Требования |
| --- | --- |
| [0.1 — Создание и открытие проекта](tickets/story-open-project.md) | E00-REQ-01, E00-REQ-02, E00-REQ-03, E00-REQ-04 |
| [0.2 — Задача с промптом и изолированный Build](tickets/story-task-worktree.md) | E00-REQ-05, E00-REQ-06, E00-REQ-07, E00-REQ-08, E00-REQ-09, E00-REQ-10, E00-REQ-13 |
| [0.3 — Реестр инструментов проекта](tickets/story-project-tools.md) | E00-REQ-11, E00-REQ-12 |

## Done when

Утверждённые сценарии приёмки

| Стори | Действие пользователя | Проверяемый результат |
| --- | --- | --- |
| 0.1 — Инициализация проекта | Создать проект с нуля. Отдельно открыть существующую папку с файлами без Git-репозитория и принять предложение инициализировать Git. Добавить термин в глоссарий и снова открыть проект. | При открытии папки без репозитория Composer сразу показывает предложение. После согласия пользователя в папке появляется Git-репозиторий. В обоих проектах есть служебная папка `.wf-composer/` с конфигурацией, `glossary.md` и `kb/`. При повторном открытии сохраняются исходные файлы и запись в глоссарии. |
| 0.2 — Создание задачи, ID и изоляция | В одном проекте сохранить две задачи с текстовыми промптами. Снова открыть проект, затем запустить первую задачу с Build. Пока она выполняется, запустить вторую с Build. | У каждой задачи сохранён её промпт и собственный ID формата `[PROJ_KEY]-[NUM]-[SLUG]`. При одиночном запуске у первой задачи уже есть своя ветка и worktree. Вторая задача получает другую ветку и worktree. Codex CLI выполняет Build в рабочей папке соответствующей задачи. Файл, изменённый в одной, остаётся прежним в другой. |
| 0.3 — Реестр инструментов | Указать для языка проекта команды линтера и тестов, сохранить настройки и повторно открыть проект. | В реестре этого проекта видны сохранённые команды и их назначение. Реестр также поддерживает команды анализа безопасности и сложности из 0.3. |

### Проверка отказа от инициализации Git (0.1 и 0.2)

1. Открыть папку без Git и отклонить предложение создать репозиторий. Проект открывается.
2. Создать задачу, добавить в неё эпик и стори, сохранить и отредактировать их тексты. Репозиторий для этих действий не требуется.
3. В этом же проекте запустить одну задачу с включённым Build. До создания worktree Composer повторно предлагает инициализировать Git.

### Выбор базовой ветки (0.2)

Перед запуском задачи с включённым Build в качестве базы выбрана текущая ветка проекта. Пользователь может выбрать другую ветку. Composer создаёт ветку задачи от выбранной базы и открывает её в отдельном worktree.

Для проверки подготовить две ветки с разными последними коммитами. Запустить одну задачу с выбором по умолчанию, затем другую с явно выбранной второй веткой. До первого коммита задачи HEAD каждого worktree должен совпадать с коммитом соответствующей базовой ветки на момент создания.

### Первый Build в репозитории без коммитов (0.2)

При первом запуске `Build` в Git-репозитории без коммитов Composer предлагает создать пустой начальный коммит. После согласия пользователя этот коммит становится базой для ветки и worktree задачи.

Проверка: создать в проекте два файла, подготовить один из них к коммиту и запустить `Build`. После согласия дерево начального коммита пусто, оба файла остаются в папке проекта, а подготовленный файл по-прежнему находится в индексе. При запуске в репозитории с существующим коммитом Composer сразу использует выбранную базовую ветку.

## Notes

- Decision: Эпик 0 выбран для детализации. Два способа описания эпиков и стори задачи (вручную или с помощью агента) остаются в области 3.1.
- Decision: Владелец утвердил карточки 0.1–0.3. Создание задачи с текстовым промптом входит в 0.2 вместе с присвоением ID. Стори 0.2 и 0.3 зависят от 0.1 и могут выполняться независимо друг от друга.
- Decision: При открытии папки без Git-репозитория Composer сразу предлагает его инициализировать.

- Decision: После отказа проект открывается, пользователь может писать задачи, эпики и стори. При запуске задачи, требующей Git worktree, Composer повторяет предложение инициализировать Git, если репозиторий по-прежнему отсутствует.

## References

[Карта инициативы](../../initiative-workflow-composer.md) · [ТЗ](../../../../docs/workflow-composer-source.md) · [Уточнения](../../../notes/workflow-composer-source.md)
