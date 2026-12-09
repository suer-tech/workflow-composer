---
id: 5
type: story
title: "Авто (Router Agent)"
parent: epic-presets
covers: ["E01-REQ-24","E01-REQ-25","E01-REQ-26","E01-REQ-27"]
invariants: [INV-1, INV-2]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md","docs/workflow-composer-source.md","_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md"]
after: [1,2,3,4]
risk: medium
refined: true
---

# 1.5 — Авто (Router Agent)

Пользователь видит причину выбора конфигурации и может изменить её до запуска.

## Requirements

- **E01-REQ-24** — The router shall use the task prompt and affected modules to select a built-in preset or custom configuration.
- **E01-REQ-25** — Composer shall apply a router proposal only when its rationale is available for display before execution.
- **E01-REQ-26** — Composer shall run the configuration last selected by the user after routing.
- **E01-REQ-27** — IF routing fails validation or execution, THEN Composer shall preserve the current configuration.

## Verification

| Требование | Вход или действие | Ожидаемый результат |
| --- | --- | --- |
| E01-REQ-24 | Подать два ответа роутера на подготовленных данных — имя Standard и пользовательский граф. | В обоих запросах доступны промпт и модули. В инспекторе появляется соответствующая конфигурация. |
| E01-REQ-25 | Для задачи с изменением Core вернуть Deep с причиной выбора. | До запуска видны выбор Deep и объяснение, связывающее изменение Core с проверкой человеком. |
| E01-REQ-26 | Изменить предложенный движок и нажать обычный запуск. | До команды запуска фазы не выполняются. Plan использует изменённый движок. |
| E01-REQ-27 | Вернуть неизвестный пресет, JSON с нарушенным порядком, ответ без причины и ошибку агента по отдельности. | Каждый раз прежняя конфигурация цела, задача не запущена. Видна причина ошибки, доступны повтор Auto и ручной выбор. |

## Invariants & Boundaries

INV-1 — порядок восьми фаз. INV-2 — пропуск Verify, Review и Approve при выключенном Build. Для каждого режима применяются [общие проверки эпика](../epic-presets.md#done-when).
