---
id: 3
type: story
title: "Сложный (Deep Engineering)"
parent: epic-presets
covers: ["E01-REQ-12","E01-REQ-13","E01-REQ-14","E01-REQ-15","E01-REQ-16","E01-REQ-17","E01-REQ-18","E01-REQ-19","E01-REQ-20"]
invariants: [INV-1, INV-2]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md","docs/workflow-composer-source.md","_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md"]
after: [2,"2.3","2.6"]
risk: medium
refined: true
---

# 1.3 — Сложный (Deep Engineering)

Пользователь согласует системный дизайн и принимает результат задачи при изменении Core.

## Requirements

- **E01-REQ-12** — Deep Engineering shall enable all eight phases.
- **E01-REQ-13** — Enrich shall continue the Deep brief until all identified edge cases are addressed.
- **E01-REQ-14** — Architect shall submit Mermaid design diagrams to Hybrid review before Plan.
- **E01-REQ-15** — Deep Engineering shall select BMAD for SDD planning by default.
- **E01-REQ-16** — Test-First shall produce pre-code tests using a control flow graph.
- **E01-REQ-17** — Deep Engineering shall enable mutation testing, SAST and complexity measurements in Verify.
- **E01-REQ-18** — Deep Engineering shall enable adversarial assessment of review findings.
- **E01-REQ-19** — Deep Engineering shall require two consecutive clean review runs per story.
- **E01-REQ-20** — IF a task changes DDD Core, THEN Deep Engineering shall request one human approval after every story completes review.

## Verification

| Требование | Вход или действие | Ожидаемый результат |
| --- | --- | --- |
| E01-REQ-12 | Открыть Deep после Standard. | Все восемь фаз включены в порядке INV-1. |
| E01-REQ-13 | После первого ответа оставить известный пограничный случай открытым. | Бриф продолжается до разбора этого случая. |
| E01-REQ-14 | Дать агенту согласовать диаграмму, затем человеку отклонить её. | Plan ждёт принятия человеком исправленного дизайна после агентной проверки. |
| E01-REQ-15 | Принять дизайн и перейти в Plan. | Выбран BMAD. |
| E01-REQ-16 | Дать задачу с двумя условными ветвями. | До Build доступны CFG и тесты для ветвлений. |
| E01-REQ-17 | Завершить Build и открыть результаты Verify. | Доступны результаты мутационных тестов, SAST и измерения сложности наряду с тестами и линтером. |
| E01-REQ-18 | Передать Adversarial спорную находку. | В итоговом ревью видно, подтверждена находка или отклонена. |
| E01-REQ-19 | Закончить одно чистое ревью каждой из двух стори. | Обе ждут второго чистого прогона. |
| E01-REQ-20 | В первой из двух стори изменить Core. Повторить запуск с изменениями только в Supporting. | В первом запуске один общий запрос после обеих стори. Во втором общая приёмка пропускается. |

## Invariants & Boundaries

INV-1 — порядок восьми фаз. INV-2 — пропуск Verify, Review и Approve при выключенном Build. Для каждого режима применяются [общие проверки эпика](../epic-presets.md#done-when).
