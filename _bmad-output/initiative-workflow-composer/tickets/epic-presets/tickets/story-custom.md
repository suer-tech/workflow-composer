---
id: 4
type: story
title: "Кастом (Конструктор)"
parent: epic-presets
covers: ["E01-REQ-21","E01-REQ-22","E01-REQ-23"]
invariants: [INV-1, INV-2]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md","docs/workflow-composer-source.md","_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md"]
after: ["7.3","2.5"]
risk: medium
refined: true
---

# 1.4 — Кастом (Конструктор)

Пользователь собирает граф на карте и повторно использует его как именованный шаблон.

## Requirements

- **E01-REQ-21** — Composer shall save the configured graph as a named user template in SQLite.
- **E01-REQ-22** — Composer shall restore saved phase settings and gates when reopening a user template.
- **E01-REQ-23** — Composer shall apply a user template as an independent task configuration.

## Verification

| Требование | Вход или действие | Ожидаемый результат |
| --- | --- | --- |
| E01-REQ-21 | Взять подготовленный граф 7.3, отключить Build, сохранить включённый Review с изменённой моделью и лимитом под новым именем. | В списке появился именованный шаблон. Исходный граф сохранил прежние настройки. |
| E01-REQ-22 | Перезапустить клиент, открыть шаблон и сравнить настройки с сохранёнными. | Флаги, порядок, модели, параметры фаз и gate совпадают. Review неактивен при выключенном Build. |
| E01-REQ-23 | Применить шаблон в двух задачах, включить Build только в первой. | В первой Review снова активен. Вторая задача и повторно открытый шаблон сохраняют исходные настройки. |

## Invariants & Boundaries

INV-1 — порядок восьми фаз. INV-2 — пропуск Verify, Review и Approve при выключенном Build. Для каждого режима применяются [общие проверки эпика](../epic-presets.md#done-when).
