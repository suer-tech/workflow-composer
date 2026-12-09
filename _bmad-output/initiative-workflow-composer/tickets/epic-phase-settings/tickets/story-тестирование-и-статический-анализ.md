---
id: 4
type: story
title: "Тестирование и статический анализ"
parent: epic-phase-settings
covers: ["E02-REQ-09","E02-REQ-10","E02-REQ-11","E02-REQ-12","E02-REQ-13","E02-REQ-14","E02-REQ-15","E02-REQ-16","E02-REQ-17","E02-REQ-18","E02-REQ-19","E02-REQ-49","E02-REQ-50"]
invariants: ["INV-1","INV-2"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md","_bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-project-tools.md","_bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-task-worktree.md"]
after: ["7.2","0.2","0.3"]
risk: high
refined: true
---

# 2.4 — Тестирование и статический анализ

Пользователь выбирает режим тестирования и команды проекта. Verify передаёт исход проверок в Review и при исчерпании попыток передаёт задачу на паузу по правилам 2.6.

## Requirements

- **E02-REQ-09** — WHEN TDD is selected, Test-First shall produce story tests before implementation.
- **E02-REQ-10** — WHEN post-code generation is selected, Verify shall create the tests after implementation.
- **E02-REQ-11** — WHEN CFG is selected, the generated graph shall show the conditional paths used for test design.
- **E02-REQ-12** — The test settings shall offer mutation testing for the selected language.
- **E02-REQ-13** — WHEN mutation testing is active, Verify shall execute the chosen mutation tool.
- **E02-REQ-14** — The Verify inspector shall list the current project’s registered checks for the selected language and purpose.
- **E02-REQ-15** — The executor shall use the task worktree as the working directory for a registered check.
- **E02-REQ-16** — IF an enabled test or lint command exits unsuccessfully, THEN the executor shall withhold Review even with the Verify gate off.
- **E02-REQ-17** — WHEN an enabled test or linter fails and corrections remain, the executor shall rerun the affected story from Build through its enabled checks.
- **E02-REQ-18** — WHEN a tool supplies coverage measurements, the task report shall reproduce the measured code and branch values in every preset.
- **E02-REQ-19** — The executor shall make the same transition for identical check outcomes at different coverage percentages.
- **E02-REQ-49** — The executor shall install missing implementation and test prerequisites before the task uses them.
- **E02-REQ-50** — IF an enabled check has no registered command, THEN the executor shall prepare a command that runs the check in the task environment.

## Invariants & Boundaries

- INV-1 — Единый порядок фаз.
- INV-2 — Verify, Review и Approve пропускаются при выключенном Build.

## Verification

| Требования E02-REQ | Условия и действие | Наблюдаемый результат |
| --- | --- | --- |
| 09, 10, 11 | Проверить функцию с двумя исходами условия сначала в TDD с CFG, затем с генерацией тестов после кода. | В TDD до Build видны тесты и оба исхода на графе. В Post-code тесты создаются в Verify после Build. |
| 12, 13 | В двух запусках для одного языка включить и выключить мутационное тестирование. | В первом Verify вызывает выбранный инструмент и получает результат, во втором вызова нет. |
| 14, 15, 49, 50 | Задать разные тестовые команды для одного языка в двух проектах. Затем взять проект без команды и зависимостей. | В первом опыте вызвана команда текущего проекта в worktree задачи. Во втором инструменты установлены к первому использованию, подготовленная команда действительно запускает тесты. |
| 16, 17 | Две стори, Verify с проверкой выхода Off. Для второй вернуть код 1 только из тестов, затем в отдельном запуске только из линтера. | Review второй стори ждёт. В пределах лимита она возвращается в Build и повторяет Verify. Результат первой сохраняется. При выключенном Build вызовов Verify нет. |
| 18, 19 | После исправления вернуть код 0 и измерения покрытия кода 74%, веток 51%. Повторить в пресетах с другими измерениями. | При одинаковых результатах проверок переход одинаков. В `summary_report.md` видны фактические показатели соответствующего запуска. |

## References

[Требования эпика и сценарии приёмки](../epic-phase-settings.md) · [Инварианты инициативы](../../../initiative-workflow-composer.md#invariants) · [исполнение фаз](../../epic-pipeline/tickets/story-исполнение-фаз.md) · [карта и инспектор](../../epic-pipeline/tickets/story-карта-и-инспектор.md) · [project tools](../../epic-projects/tickets/story-project-tools.md) · [task worktree](../../epic-projects/tickets/story-task-worktree.md)

## Notes

Оценка риска — high. Пропущенная команда может допустить к ревью стори с падающими тестами. Дополнительно повторить ошибку при режиме Hybrid на выходе Verify.
