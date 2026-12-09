---
id: 1
type: story
title: "Создание и открытие проекта"
parent: epic-projects
covers: ["E00-REQ-01", "E00-REQ-02", "E00-REQ-03", "E00-REQ-04"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-projects/epic-projects.md", "docs/workflow-composer-source.md", "_bmad-output/notes/workflow-composer-source.md"]
after: []
refined: true
---

# 0.1 — Создание и открытие проекта

Пользователь создаёт проект или открывает существующую папку. Composer подготавливает рабочие файлы и предлагает подключить Git.

## Requirements

- **E00-REQ-01** — Composer shall initialize new and imported project folders with configuration, glossary.md and kb/ under .wf-composer/.
- **E00-REQ-02** — WHEN a project is reopened, Composer shall preserve its files and existing glossary entries.
- **E00-REQ-03** — IF the opened folder has no Git repository, THEN Composer shall offer Git initialization immediately.
- **E00-REQ-04** — IF the user declines Git initialization, THEN Composer shall open the project for writing.

## Verification

| Требование | Как проверить | Ожидаемый результат |
| --- | --- | --- |
| E00-REQ-01 | Создать проект и импортировать другую папку с исходниками. | В обоих проектах доступны конфигурация, глоссарий и база знаний. |
| E00-REQ-02 | Дополнить глоссарий и повторно открыть папку. | Исходники и добавленный термин сохранены. |
| E00-REQ-03 | Открыть папку без Git и согласиться на инициализацию. | Предложение появляется при открытии. После согласия папка становится репозиторием. |
| E00-REQ-04 | Отклонить предложение и открыть проект. | Папка открыта без создания .git. После отказа доступна запись в глоссарий. Сохранение промпта проверяется вместе с 0.2, текстов эпиков и стори — с 3.1. |

[Эпик и согласованные сценарии](../epic-projects.md)
