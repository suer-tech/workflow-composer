---
id: 1
source_id: "5.1"
type: story
title: "Канбан-доска и файловый обозреватель"
parent: epic-kanban
covers: ["E05-REQ-01","E05-REQ-02","E05-REQ-03","E05-REQ-04","E05-REQ-05","E05-REQ-06","E05-REQ-07","E05-REQ-08","E05-REQ-09","E05-REQ-10","E05-REQ-11"]
invariants: ["INV-2","INV-3"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-kanban/epic-kanban.md","docs/workflow-composer-source.md","_bmad-output/notes/workflow-composer-source.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md","_bmad-output/initiative-workflow-composer/tickets/epic-orchestration/epic-orchestration.md","_bmad-output/initiative-workflow-composer/tickets/epic-projects/epic-projects.md"]
after: ["0.2","7.1","3.1"]
risk: medium
refined: true
---

# 5.1 — Канбан-доска и файловый обозреватель

Исходный ID из ТЗ — **5.1**. Адрес карточки в BMAD — **5.1**.

Пользователь выбирает проект, находит задачу по текущему состоянию и проверяет её файлы и изменения прямо в браузере.

## Requirements

- **E05-REQ-01** — The board shall present the eight phases in workflow order between Backlog and Done.
- **E05-REQ-02** — WHEN a user selects a project, the board shall show only tasks belonging to that project.
- **E05-REQ-03** — WHEN a run reports a phase transition, the task card shall show the actual phase of the current run.
- **E05-REQ-04** — WHILE a task awaits a human decision, the board shall keep its card in its current phase and indicate the pending decision.
- **E05-REQ-05** — WHEN task completion is reported, the board shall place the task in Done.
- **E05-REQ-06** — WHEN a user opens a task with a worktree, the file browser shall display that worktree's file tree.
- **E05-REQ-07** — The task diff shall compare the current worktree with the base commit recorded at run start.
- **E05-REQ-08** — The task diff shall include uncommitted additions, edits and deletions.
- **E05-REQ-09** — IF a task lacks a worktree, THEN the file browser shall indicate that its worktree is unavailable.
- **E05-REQ-10** — IF a worktree matches its run base, THEN the file browser shall indicate an empty diff.
- **E05-REQ-11** — The board shall map reported task readiness and active phases to their designated workflow columns.

## Invariants & Boundaries

INV-2 — пропуск фаз при выключенном Build. INV-3 — одна общая приёмка по задаче. Эпик 5 отображает состояние исполнения. Переходы, правила общей приёмки и создание worktree принадлежат эпикам 7, 3 и 0.

## Verification

| Требование | Вход или действие | Ожидаемый результат |
| --- | --- | --- |
| E05-REQ-01 | Открыть доску проекта. | Слева направо видны Backlog, Enrich, Architect, Plan, Test-First, Build, Verify, Review, Approve, Done. |
| E05-REQ-02 | Создать в двух проектах задачи с одинаковым заголовком. Поочерёдно выбрать проекты. | На каждой доске виден ID задачи выбранного проекта. |
| E05-REQ-03 | Провести одну задачу с двумя стори через Verify (сбой теста) → Build → Verify (успех) → Review, вторую оставить в Plan. | У первой задачи меняются колонка и фактическая фаза. Остаётся одна карточка на задачу. У второй остаётся Plan. |
| E05-REQ-04 | Остановить Plan на согласовании и продолжить после решения. Повторить с общим Approve двух стори. | На паузе карточка в своей фазе с отметкой ожидания, после решения отображает следующее фактическое состояние. На общей приёмке один запрос по задаче. |
| E05-REQ-05 | Запустить только Enrich и Plan. Отдельно открыть задачу с ожидающей общей приёмкой и готовым отчётом. | Завершённая задача в Done без посещения пропущенных фаз. Задача на приёмке остаётся в Approve до согласия и события завершения. |
| E05-REQ-06 | Создать в worktree двух задач разные файлы. Открыть каждую задачу. | В браузере показаны пути и содержимое файлов выбранной задачи. |
| E05-REQ-07 | После старта с A изменить базовую ветку отдельным коммитом B. В worktree задачи изменить строку и закоммитить. | В браузере для выбранного файла показано изменение относительно A. Правки только из B отсутствуют. |
| E05-REQ-08 | В worktree создать новый неиндексированный файл, изменить существующий, удалить третий. Открыть diff каждого. | Видны добавленные, заменённые и удалённые строки трёх файлов, включая удалённый путь. |
| E05-REQ-09 | Выбрать задачу без Build и без worktree. | Видно, что у задачи нет рабочей папки. Изменения соседней задачи не открываются. |
| E05-REQ-10 | Выбрать задачу с worktree, совпадающим с базовым коммитом. | Дерево доступно, рядом с diff видно, что изменений нет. |
| E05-REQ-11 | Сохранить задачу, получить событие готовности, затем последовательно подать события активных фаз по таблице эпика. | До начала фаз карточка остаётся в Backlog. Каждая активная фаза соответствует своей строке таблицы. Завершение первой из двух стори не закрывает задачу. |

[Эпик и сквозной сценарий](../epic-kanban.md#done-when)
