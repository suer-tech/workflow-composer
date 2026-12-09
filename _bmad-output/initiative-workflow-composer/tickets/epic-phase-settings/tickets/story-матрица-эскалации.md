---
id: 6
type: story
title: "Матрица эскалации"
parent: epic-phase-settings
covers: ["E02-REQ-32","E02-REQ-33","E02-REQ-34","E02-REQ-35","E02-REQ-36","E02-REQ-37","E02-REQ-38","E02-REQ-39","E02-REQ-40","E02-REQ-41"]
invariants: ["INV-1","INV-2","INV-3"]
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md","_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md","_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-карта-и-инспектор.md"]
after: [4,5]
risk: high
refined: true
---

# 2.6 — Матрица эскалации

При исчерпании исправлений после Verify или Review пользователь выбирает дальнейший маршрут. Для общей приёмки доступны признаки изменения Core и контрактов, а также сигнал сканера и заключение Review из 2.5.

## Requirements

- **E02-REQ-32** — IF a further correction exceeds the available attempts, THEN the executor shall wait for a human decision.
- **E02-REQ-33** — At each correction pause, Composer shall initially offer the number of attempts configured at launch.
- **E02-REQ-34** — The user shall be able to change the additional allowance before granting it.
- **E02-REQ-35** — WHEN the user grants further attempts, the executor shall resume Build corrections within that allowance for the affected story.
- **E02-REQ-36** — Composer shall offer Architect at the correction pause only when the launch configuration enabled that phase.
- **E02-REQ-37** — WHEN the user chooses Architect, the executor shall restart the affected story there.
- **E02-REQ-38** — WHEN the active Core rule matches, Composer shall request one common Approve after all stories finish their cycles.
- **E02-REQ-39** — WHEN security confirmation is active, Composer shall include dismissed scanner signals among the reasons for common Approve.
- **E02-REQ-40** — WHEN security confirmation is off, Composer shall disregard a dismissed signal when evaluating that approval trigger.
- **E02-REQ-41** — WHEN contract approval applies, Composer shall submit every inter-task contract edit for acceptance on the task that introduced it.

## Invariants & Boundaries

- INV-1 — Единый порядок фаз.
- INV-2 — Verify, Review и Approve пропускаются при выключенном Build.
- INV-3 — Одна общая приёмка по задаче.

## Verification

| Требования E02-REQ | Условия и действие | Наблюдаемый результат |
| --- | --- | --- |
| 32, 33, 34, 35 | Задать 10 попыток. После десятой неудачи оставить паузу без ответа. Затем в разных запусках подтвердить ещё 10 или ввести 3. | До подтверждения вызовов Build нет. Следующая пауза наступает после 20 или 13 суммарных попыток, значение по умолчанию снова 10. |
| 36, 37 | На паузе проверить две конфигурации запуска, с Architect и без него. | В первом случае можно продолжить Build или вернуть затронутую стори в Architect. При возврате первым вызывается Architect. Во втором доступно продолжение Build. |
| 38 | Выбрать DDD Core единственным условием Approve. Первая из двух стори меняет Core, вторая ещё выполняется. Повторить без изменений Core. | Общий запрос приходит один раз после успешного завершения обеих стори. В контрольном запуске запроса нет. |
| 39, 40 | В двух запусках сканер даёт сигнал, который ревью признаёт ложным. По очереди включить и выключить подтверждение человеком, исключить другие причины вызова. | Включённое правило приводит к общей приёмке, выключенное оставляет задачу без запроса по этому сигналу. |
| 41 | При условной приёмке межзадачных контрактов сначала добавить необязательное поле, затем в отдельном запуске удалить обязательное. | После завершения стори оба изменения выносятся на общую приёмку задачи, внёсшей правку. |

## References

[Требования эпика и сценарии приёмки](../epic-phase-settings.md) · [Инварианты инициативы](../../../initiative-workflow-composer.md#invariants) · [исполнение фаз](../../epic-pipeline/tickets/story-исполнение-фаз.md) · [карта и инспектор](../../epic-pipeline/tickets/story-карта-и-инспектор.md)

## Notes

Оценка риска — high. Неверный маршрут может запустить лишние исправления или пропустить обязательную приёмку. Дополнительно проверить два одновременно сработавших правила с одним общим запросом.
