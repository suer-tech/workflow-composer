---
id: 7
type: story
title: "Редактор промптов и Автокоммит"
parent: epic-phase-settings
covers: ["E02-REQ-42","E02-REQ-43","E02-REQ-44","E02-REQ-45","E02-REQ-46"]
invariants: ["INV-1"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-сохранение-конфигурации.md"]
after: ["7.3"]
risk: medium
refined: true
---

# 2.7 — Редактор промптов и Автокоммит

Пользователь меняет системные промпты ролей и настройки автокоммита. При подготовке автоматического коммита Composer генерирует сообщение по Conventional Commits.

## Requirements

- **E02-REQ-42** — The inspector shall allow editing the system prompt of each executor and reviewer role.
- **E02-REQ-43** — WHEN a role prompt changes, Composer shall preserve its earlier and new versions in SQLite.
- **E02-REQ-44** — WHEN dispatching an agent, Composer shall supply the system prompt configured for that role.
- **E02-REQ-45** — The workflow completion settings shall provide the automatic commit switch.
- **E02-REQ-46** — WHEN automatic commit prepares a message, the generator shall produce a Conventional Commits message.

## Invariants & Boundaries

- INV-1 — Единый порядок фаз.

## Verification

| Требования E02-REQ | Условия и действие | Наблюдаемый результат |
| --- | --- | --- |
| 42, 43, 44 | Сохранить две версии промпта ревьюера и отдельный текст исполнителя. Заново открыть настройки и вызвать обе роли. | В SQLite сохранились обе версии промпта ревьюера. Каждый вызов получает текст, выбранный для своей роли. |
| 45, 46 | Переключить автокоммит в настройках завершения, сохранить и открыть воркфлоу. При включённой настройке подготовить сообщение для исправления ошибки. | Состояние переключателя восстановлено вне списка фаз. Сгенерированное сообщение соответствует Conventional Commits, например `fix: исправить расчёт суммы`. |

## References

[Требования эпика и сценарии приёмки](../epic-phase-settings.md) · [Инварианты инициативы](../../../initiative-workflow-composer.md#invariants) · [исполнение фаз](../../epic-pipeline/tickets/story-исполнение-фаз.md) · [карта и инспектор](../../epic-pipeline/tickets/story-карта-и-инспектор.md) · [сохранение конфигурации](../../epic-pipeline/tickets/story-сохранение-конфигурации.md)

## Notes

Оценка риска — medium. Перепутанные роли получают чужие инструкции, а неверное сохранение теряет версии.
