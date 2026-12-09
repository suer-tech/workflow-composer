---
type: epic
title: "Эпик 1. Уровни воркфлоу (Пресеты и Авто-режим)"
parent: initiative-workflow-composer
covers: [CAP-1]
invariants: [INV-1, INV-2]
refined: true
sources: ["_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "docs/workflow-composer-source.md", "_bmad-output/notes/workflow-composer-source.md"]
---

# Эпик 1. Уровни воркфлоу (Пресеты и Авто-режим)

## Outcome

Пользователь выбирает глубину проработки задачи, сохраняет свой шаблон или получает обоснованный выбор режима от агента.

## Boundaries

Границы пяти стори и зависимости приведены в матрице ниже. Схему конфигурации предоставляет 7.3, настройки проверок — эпик 2.

## Requirements

### 1.1 — Легкий (Fast Track)

- **E01-REQ-01** — Preset 1.1 shall enable only Enrich, Plan, Build, Verify and Review.
- **E01-REQ-02** — Preset 1.1 shall select the one-to-three-question brief.
- **E01-REQ-03** — Preset 1.1 shall select the plan.md engine.
- **E01-REQ-04** — Preset 1.1 shall enable project tests and linters in Verify.
- **E01-REQ-05** — Preset 1.1 shall select immediate Review with two consecutive clean runs.

### 1.2 — Средний (Standard SDD)

- **E01-REQ-06** — Standard SDD shall enable only Enrich, Plan, Build, Verify and Review.
- **E01-REQ-07** — Standard SDD shall select the five-to-seven-question brief.
- **E01-REQ-08** — Enrich shall supply code research findings to Plan through context_pack.md.
- **E01-REQ-09** — Standard SDD shall select BMAD as the default planning engine.
- **E01-REQ-10** — Standard SDD shall select post-code test generation in Verify.
- **E01-REQ-11** — Standard SDD shall select immediate Review with two consecutive clean runs.

### 1.3 — Сложный (Deep Engineering)

- **E01-REQ-12** — Deep Engineering shall enable all eight phases.
- **E01-REQ-13** — Enrich shall continue the Deep brief until all identified edge cases are addressed.
- **E01-REQ-14** — Architect shall submit Mermaid design diagrams to Hybrid review before Plan.
- **E01-REQ-15** — Deep Engineering shall select BMAD for SDD planning by default.
- **E01-REQ-16** — Test-First shall produce pre-code tests using a control flow graph.
- **E01-REQ-17** — Deep Engineering shall enable mutation testing, SAST and complexity measurements in Verify.
- **E01-REQ-18** — Deep Engineering shall enable adversarial assessment of review findings.
- **E01-REQ-19** — Deep Engineering shall require two consecutive clean review runs per story.
- **E01-REQ-20** — IF a task changes DDD Core, THEN Deep Engineering shall request one human approval after every story completes review.

### 1.4 — Кастом (Конструктор)

- **E01-REQ-21** — Composer shall save the configured graph as a named user template in SQLite.
- **E01-REQ-22** — Composer shall restore saved phase settings and gates when reopening a user template.
- **E01-REQ-23** — Composer shall apply a user template as an independent task configuration.

### 1.5 — Авто (Router Agent)

- **E01-REQ-24** — The router shall use the task prompt and affected modules to select a built-in preset or custom configuration.
- **E01-REQ-25** — Composer shall apply a router proposal only when its rationale is available for display before execution.
- **E01-REQ-26** — Composer shall run the configuration last selected by the user after routing.
- **E01-REQ-27** — IF routing fails validation or execution, THEN Composer shall preserve the current configuration.

## Story coverage matrix

| Исходная стори | Требования | Зависит от |
| --- | --- | --- |
| [1.1 — Легкий (Fast Track)](tickets/story-fast-track.md) | E01-REQ-01 … E01-REQ-05 | 7.3, 2.1, 2.2, 2.4, 2.5 |
| [1.2 — Средний (Standard SDD)](tickets/story-standard-sdd.md) | E01-REQ-06 … E01-REQ-11 | 1.1, 2.1, 2.2 |
| [1.3 — Сложный (Deep Engineering)](tickets/story-deep-engineering.md) | E01-REQ-12 … E01-REQ-20 | 1.2, 2.3, 2.6 |
| [1.4 — Кастом (Конструктор)](tickets/story-custom.md) | E01-REQ-21 … E01-REQ-23 | 7.3, 2.5 |
| [1.5 — Авто (Router Agent)](tickets/story-router-agent.md) | E01-REQ-24 … E01-REQ-27 | 1.1, 1.2, 1.3, 1.4 |

## Notes

- Decision: 2026-12-09. Агент-представитель владельца согласовал заводские значения по ТЗ 1.1–1.3 и настройкам 2.1–2.6. Во всех трёх брифах исходный респондент — человек, перед запуском доступен AI-консилиум. Fast и Standard запускают Review автоматически после успешного Verify.
- Decision: 2026-12-09. Где выполняется Code Research в Standard? По решению представителя исследование входит в Enrich до Plan согласно принятому графу 7.1. BMAD выбран по умолчанию для обоих SDD-пресетов.
- Decision: 2026-12-09. Когда Deep ждёт человека? Представитель подтвердил обязательное согласование дизайна в Hybrid и отдельный условный Approve по фактическому изменению Core. Основание — стори 2.3, 2.6 и 7.1.
- Decision: 2026-12-09. Что меняется при работе с Кастом и Авто? Представитель выбрал независимую копию шаблона и редактируемое предложение Auto. Ошибка Auto сохраняет текущий выбор с возможностью повторить запрос или выбрать режим вручную. Основание — повторное применение шаблона и выбор графа перед запуском в ТЗ 1.4–1.5 и 7.3.

- Decision: 2026-12-09. Представитель владельца согласовал пять карточек и порядок 1.1–1.5. Fast подключает выбор заводской конфигурации, Standard добавляет настройки SDD для Deep. Кастом использует граф 7.3 и может разрабатываться параллельно с заводскими профилями. Auto использует готовые профили и применение пользовательского графа. Карта и инспектор 7.2 приняты как UX-контракт. Отдельные макеты для этого эпика не требуются.

## Invariants

- **INV-1** — The editor, stored configuration and executor shall use the eight phases in the agreed order.
- **INV-2** — IF Build is disabled, THEN the executor shall skip Verify, Review and Approve.

## Done when

Сохранить пользовательский шаблон, снова открыть его и сравнить настройки. Для автоматического выбора увидеть обоснование роутера.

Проверить, что ни один пресет не требует достижения заданного процента покрытия кода или веток.

Для каждого режима сравнить карту, сохранённый JSON и трассу запуска. При выключенном Build три последующие фазы пропускаются. На двух успешных запусках с разным измеренным покрытием проверить оба фактических процента в отчёте без порога приёмки. В каждом заводском пресете проверить исходного респондента Human и замену на AI-консилиум. Сценарии переключения, отказа и повторного применения приведены в пяти карточках.

Исполнение фаз принадлежит эпику 7, работа проверок и правила эскалации — эпику 2. Здесь проверяется выбор их настроек.

## References

[Карта инициативы](../../initiative-workflow-composer.md) · [ТЗ](../../../../docs/workflow-composer-source.md) · [Уточнения](../../../notes/workflow-composer-source.md)
