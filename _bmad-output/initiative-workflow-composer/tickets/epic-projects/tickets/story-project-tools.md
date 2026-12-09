---
id: 3
type: story
title: "Реестр инструментов проекта"
parent: epic-projects
covers: ["E00-REQ-11", "E00-REQ-12"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-projects/epic-projects.md", "docs/workflow-composer-source.md", "_bmad-output/notes/workflow-composer-source.md"]
after: [1]
refined: true
---

# 0.3 — Реестр инструментов проекта

Пользователь связывает язык и назначение проверки с CLI-командой в настройках конкретного проекта.

## Requirements

- **E00-REQ-11** — Composer shall associate project languages with CLI commands for linting, tests, security analysis and complexity measurement.
- **E00-REQ-12** — WHEN the project is reopened, Composer shall restore that project’s configured CLI commands.

## Verification

| Требование | Как проверить | Ожидаемый результат |
| --- | --- | --- |
| E00-REQ-11 | Назначить языку команды для линтера, тестов, SAST/DAST и измерения сложности или CRAP. | В реестре видны язык, назначение и текст каждой сохранённой команды. |
| E00-REQ-12 | Для одного языка задать разные тестовые команды в двух проектах. Изменить команду первого проекта, затем повторно открыть оба. | Каждый проект показывает собственную команду. Изменение первого проекта сохранилось только в его настройках. |

[Эпик и согласованные сценарии](../epic-projects.md)
