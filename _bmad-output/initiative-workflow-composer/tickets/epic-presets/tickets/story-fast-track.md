---
id: 1
type: story
title: "Легкий (Fast Track)"
parent: epic-presets
covers: ["E01-REQ-01","E01-REQ-02","E01-REQ-03","E01-REQ-04","E01-REQ-05"]
invariants: [INV-1, INV-2]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md","docs/workflow-composer-source.md","_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md"]
after: ["7.3","2.1","2.2","2.4","2.5"]
risk: medium
refined: true
---

# 1.1 — Легкий (Fast Track)

Пользователь выбирает короткий цикл для небольшой правки.

## Requirements

- **E01-REQ-01** — Preset 1.1 shall enable only Enrich, Plan, Build, Verify and Review.
- **E01-REQ-02** — Preset 1.1 shall select the one-to-three-question brief.
- **E01-REQ-03** — Preset 1.1 shall select the plan.md engine.
- **E01-REQ-04** — Preset 1.1 shall enable project tests and linters in Verify.
- **E01-REQ-05** — Preset 1.1 shall select immediate Review with two consecutive clean runs.

## Verification

| Требование | Вход или действие | Ожидаемый результат |
| --- | --- | --- |
| E01-REQ-01 | Выбрать Fast Track из подготовленного восьмифазного графа 7.3. | На карте активны только Enrich, Plan, Build, Verify и Review. |
| E01-REQ-02 | Пройти бриф на небольшой правке. | От одного до трёх вопросов. |
| E01-REQ-03 | Принять бриф и завершить Plan. | План доступен в plan.md. |
| E01-REQ-04 | Вернуть код 1 сначала из линтера, затем в отдельном запуске из тестов. | В каждом случае затронутая стори возвращается в Build до Review. |
| E01-REQ-05 | После успешного Verify получить чистое ревью, дефект, затем два чистых прогона. | Review запускается автоматически. Дефект сбрасывает счётчик. Второй чистый прогон после исправления завершает ревью. |

## Invariants & Boundaries

INV-1 — порядок восьми фаз. INV-2 — пропуск Verify, Review и Approve при выключенном Build. Для каждого режима применяются [общие проверки эпика](../epic-presets.md#done-when).
