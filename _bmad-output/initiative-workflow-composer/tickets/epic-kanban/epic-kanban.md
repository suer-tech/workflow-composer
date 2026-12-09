---
type: epic
title: "Эпик 5. Отслеживание прогресса через канбан"
parent: initiative-workflow-composer
covers: [CAP-5]
invariants: [INV-2, INV-3]
refined: true
sources: ["_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "docs/workflow-composer-source.md", "_bmad-output/notes/workflow-composer-source.md"]
---

# Эпик 5. Отслеживание прогресса через канбан

## Outcome

Пользователь находит задачу на доске выбранного проекта и проверяет дерево файлов и diff.

## Boundaries

Исходные стори этого эпика:

- **5.1** — Канбан-доска и файловый обозреватель

Эпик 5 отображает состояние исполнения. Переходы, правила общей приёмки и создание worktree принадлежат эпикам 7, 3 и 0.

## Requirements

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

## Соответствие событий колонкам

| Событие или состояние задачи | Колонка |
| --- | --- |
| Задача сохранена, готовность и активная фаза ещё не объявлены | Backlog |
| Объявлена готовность к исполнению, активная фаза ещё не началась | Ready |
| Enrich, Architect, Plan | Briefing/Design |
| Test-First, Verify, Review | Testing/Review |
| Build | In Progress |
| Фактическое ожидание обязательного решения человека, включая Approve | Human Action Needed |
| Завершена задача после применимой приёмки и отчёта | Done |

Назначенный респондент Human сам по себе колонку не меняет. Пока действует запрос к человеку, его колонка имеет приоритет. Стори одной задачи в первой версии исполняются последовательно.

## Invariants

- **INV-2** — IF Build is disabled, THEN the executor shall skip Verify, Review and Approve.
- **INV-3** — WHEN all story cycles finish successfully, the enabled Approve phase shall request one decision for the entire task.

## Story coverage matrix

| Исходный ID из ТЗ | Адрес BMAD | Карточка | Проверяемые требования | Зависимости BMAD |
| --- | --- | --- | --- | --- |
| **5.1** | 5.1 | [Канбан-доска и файловый обозреватель](tickets/story-канбан-доска-и-файловый-обозреватель.md) | E05-REQ-01 … E05-REQ-11 | 0.2, 7.1, 3.1 |

0.2 предоставляет ID проекта и задачи, путь worktree и базовый коммит запуска. Из 7.1 приходят переходы фаз и решения человека. 3.1 связывает события разных стори с одной задачей.

## Notes

- Decision: 2026-12-09. Из какого состояния берётся колонка? Агент-представитель владельца подтвердил показ последнего фактического состояния задачи по событиям запуска и приоритет ожидания человека. Основание — стори 5.1 и граф 7.1 с возвратами и паузами.
- Decision: 2026-12-09. С чем сравнивать файлы? Агент-представитель владельца выбрал базовый коммит, зафиксированный на старте, и текущее содержимое worktree этой задачи, включая незакоммиченные добавления и удаления. Отсутствие рабочей папки и отсутствие изменений отображаются отдельно. Основание — изоляция задач в 0.2.
- Decision: 2026-12-09. Как различить Ready и ожидание человека? Агент-представитель владельца подтвердил карту состояний ниже. Согласовано с оркестратором. Основание — семь колонок 5.1, события 7.1, эскалация 2.6. Завершение отдельной стори сохраняет карточку общей задачи.

- Decision: 2026-12-09. Агент-представитель владельца согласовал карточку 5.1, её зависимости и сценарии приёмки после независимой проверки.

## Done when

Выбрать проект и задачу на доске, открыть изменённый файл и его diff, увидеть переход задачи в Human Action Needed при запросе решения.

Открыть две задачи с разными worktree и одинаковым именем файла. Провести первую через Verify (сбой теста) → Build → Verify (успех) → Review и ожидание человека. На её карточке проверить колонку, фазу и собственный diff после изменения базовой ветки. Сравнить с задачей без worktree.

## References

[Карта инициативы](../../initiative-workflow-composer.md) · [ТЗ](../../../../docs/workflow-composer-source.md) · [Уточнения](../../../notes/workflow-composer-source.md)
