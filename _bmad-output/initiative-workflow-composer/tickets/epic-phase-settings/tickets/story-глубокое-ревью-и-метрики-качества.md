---
id: 5
type: story
title: "Глубокое ревью и метрики качества"
parent: epic-phase-settings
covers: ["E02-REQ-20","E02-REQ-21","E02-REQ-22","E02-REQ-23","E02-REQ-24","E02-REQ-25","E02-REQ-26","E02-REQ-27","E02-REQ-28","E02-REQ-29","E02-REQ-30","E02-REQ-31","E02-REQ-51","E02-REQ-52","E02-REQ-53","E02-REQ-54","E02-REQ-55","E02-REQ-56","E02-REQ-57","E02-REQ-58","E02-REQ-59","E02-REQ-60","E02-REQ-61"]
invariants: ["INV-1","INV-2","INV-3"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md","_bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-project-tools.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-сохранение-конфигурации.md"]
after: [4,"7.3"]
risk: high
refined: true
---

# 2.5 — Глубокое ревью и метрики качества

После проверок Verify из 2.4 пользователь получает решение выбранных ревьюеров. Результат Review и исходный сигнал сканера доступны правилам эскалации 2.6.

## Requirements

- **E02-REQ-20** — The phase inspector shall allow assignment of an output judge according to that phase’s gate mode.
- **E02-REQ-21** — The inspector shall allow either automatic trigger or neither, with at most one trigger active.
- **E02-REQ-22** — The inspector shall allow independent selection of Security, Correctness, Test Completeness and Architecture Compliance reviewers.
- **E02-REQ-23** — WHEN a project security check is enabled, Verify shall invoke the selected SAST or DAST tool.
- **E02-REQ-24** — The architecture reviewer shall use the Code Researcher’s architecture findings as its reference.
- **E02-REQ-25** — The review inspector shall allow the user to set thresholds for cyclomatic complexity, cognitive complexity, duplication and CRAP.
- **E02-REQ-26** — WHEN a configured metric is available, Composer shall compare its measured value with the selected threshold.
- **E02-REQ-27** — WHEN enabled, the adversarial reviewer shall challenge findings before Review consolidates them.
- **E02-REQ-28** — Review shall return one consolidated Pass or Reject verdict.
- **E02-REQ-29** — IF reviewers confirm a defect and corrections remain, THEN the executor shall send that story to Build.
- **E02-REQ-30** — Review shall require the selected number of consecutive clean runs for each story, with two as the initial setting.
- **E02-REQ-31** — WHEN a reviewer confirms a defect, Review shall restart the clean-run count for the affected story.
- **E02-REQ-51** — Composer shall route each threshold exceedance to the configured agent or human reviewer.
- **E02-REQ-52** — The review settings shall offer a separate Pass or Reject policy for agent decisions on threshold exceedances, defaulting to Pass.
- **E02-REQ-53** — WHEN the agent judges an exceedance, its verdict for that finding shall follow the chosen policy.
- **E02-REQ-54** — WHEN a person judges an exceedance, Composer shall display the measured value and threshold for their decision.
- **E02-REQ-55** — WHEN code completion triggers Review, the executor shall wait for the story’s enabled Verify checks to pass.
- **E02-REQ-56** — WHEN the selected pre-commit hook triggers Review, the executor shall enforce the enabled Verify checks before reviewing the code.
- **E02-REQ-57** — WHEN neither trigger is selected and Review is enabled, Composer shall offer the pending review when coding finishes.
- **E02-REQ-58** — IF the selected hook has not launched Review by the end of the task’s work, THEN Composer shall offer the pending review.
- **E02-REQ-59** — WHEN the user accepts, Composer shall invoke Review using the selected reviewers and rules.
- **E02-REQ-60** — WHEN both triggers are off and the user declines Review, Composer shall begin the task report immediately.
- **E02-REQ-61** — WHEN Approve applies after a user declines Review, Composer shall wait for task acceptance before entering Done.

## Invariants & Boundaries

- INV-1 — Единый порядок фаз.
- INV-2 — Verify, Review и Approve пропускаются при выключенном Build.
- INV-3 — Одна общая приёмка по задаче.

## Verification

| Требования E02-REQ | Условия и действие | Наблюдаемый результат |
| --- | --- | --- |
| 20, 22, 23, 24 | Назначить судью Plan и поочерёдно включать роли Review. Передать правило Code Researcher и результаты зарегистрированных SAST/DAST-проверок. | План получает свой судья. Verify вызывает выбранные сканеры. В Review вызваны только выбранные роли, архитектурный ревьюер оценивает соответствие переданному правилу. |
| 25, 26 | Для обеих метрик сложности, дубликатов и CRAP установить порог выше измеренного значения, затем опустить его ниже того же значения. | При повторном измерении превышение появляется только во втором запуске для каждой метрики. |
| 51, 52, 53, 54 | При CRAP 18 и пороге 15 проверить режимы Agent, Human и Hybrid. | Agent применяет к превышению выбранный заранее вердикт, по умолчанию Pass. При настройке Reject прогон не чистый. Human видит 18 и 15 и решает сам. В Hybrid после агентного Pass решение принимает человек. |
| 27, 28, 29, 30, 31 | Дать ложный сигнал и отдельно подтверждённый дефект. При N=2 получить «чисто, дефект, чисто, чисто». Затем задать N=1. | Adversarial отсеивает ложный сигнал. Подтверждённый дефект даёт Reject, возврат этой стори в Build и сброс серии. В первом случае нужны два последних чистых прогона, во втором достаточно одного. |
| 21, 55, 56 | По очереди выбрать запуск после кода и по pre-commit, сохранить и открыть настройки. Проверить успешный и неуспешный Verify. | Активен только выбранный триггер. Первый запускает Review после кода и успешных включённых проверок, второй — по событию хука с тем же условием. Ошибка тестов блокирует Review. |
| 57, 58, 59 | Отключить оба триггера. Повторить с выбранным, но не сработавшим хуком и выключенным автокоммитом. Принять предложение ревью. | В обоих случаях по завершении работы предложено ревью. После согласия запускаются настроенные ревьюеры. После уже выполненного ревью повторного предложения нет. |
| 60, 61 | При выключенных триггерах отказаться от Review. Сравнить задачу с выбранным общим Approve и задачу с выключенным Approve. | В обоих случаях отчёт начинает формироваться сразу, вызовов Review нет. При выбранном Approve задача ждёт одного решения человека даже с готовым отчётом. При выключенном Approve обычное завершение ведёт в Done. |

Сквозная проверка INV-1–3. Сохранить воркфлоу с восемью активными фазами и двумя стори. Сопоставить на карте, в конфигурации и в журнале порядок Enrich → Architect → Plan → Test-First → Build → Verify → Review → Approve с учётом цикла каждой стори. Единственный запрос Approve приходит после обеих стори. В копии конфигурации выключить Build, оставив переключатели Verify, Review и Approve включёнными. На карте эти три фазы неактивны, в журнале нет их вызовов, запрос приёмки отсутствует.

## References

[Требования эпика и сценарии приёмки](../epic-phase-settings.md) · [Инварианты инициативы](../../../initiative-workflow-composer.md#invariants) · [исполнение фаз](../../epic-pipeline/tickets/story-исполнение-фаз.md) · [карта и инспектор](../../epic-pipeline/tickets/story-карта-и-инспектор.md) · [project tools](../../epic-projects/tickets/story-project-tools.md) · [сохранение конфигурации](../../epic-pipeline/tickets/story-сохранение-конфигурации.md)

## Notes

Оценка риска — high. Ошибочный вердикт может пропустить дефект или завершить задачу до приёмки. Дополнительно повторить отказ от Review при сработавшем условном Approve.
