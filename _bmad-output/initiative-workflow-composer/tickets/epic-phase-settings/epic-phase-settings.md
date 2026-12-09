---
type: epic
title: "Эпик 2. Конструктор воркфлоу (Настройки шагов)"
parent: initiative-workflow-composer
covers: [CAP-2]
invariants: [INV-1, INV-2, INV-3]
refined: true
sources: ["_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "docs/workflow-composer-source.md", "_bmad-output/notes/workflow-composer-source.md", "_bmad-output/initiative-workflow-composer/tickets/epic-projects/tickets/story-project-tools.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-исполнение-фаз.md"]
---

# Эпик 2. Конструктор воркфлоу (Настройки шагов)

## Outcome

Пользователь настраивает исполнителей, проверки, промпты, условия вмешательства человека и автокоммит.

## Boundaries

Исходные стори этого эпика:

- **2.1** — Уровни брифинга
- **2.2** — Движок планирования
- **2.3** — Фаза System Design
- **2.4** — Настройка тестирования и статического анализа
- **2.5** — Глубокое ревью и Метрики качества
- **2.6** — Матрица эскалации (Human-in-the-loop)
- **2.7** — Редактор промптов и Автокоммит
- **2.8** — Автокомит включен или выключен - выполняется по результатам завершения задачи

Команды проекта задаются в [реестре 0.3](../epic-projects/tickets/story-project-tools.md). [Исполнитель 7.1](../epic-pipeline/tickets/story-исполнение-фаз.md) применяет выбранные настройки к запуску. Эпик 7 также владеет картой, инспектором и форматом конфигурации в SQLite. Готовые комбинации настроек для пресетов определяет эпик 1.

## Invariants

- **INV-1** — The editor, stored configuration and executor shall use the eight phases in the agreed order.
- **INV-2** — IF Build is disabled, THEN the executor shall skip Verify, Review and Approve.
- **INV-3** — WHEN all story cycles finish successfully, the enabled Approve phase shall request one decision for the entire task.

## Requirements

Основание каждого подраздела — одноимённая стори [исходного ТЗ](../../../../docs/workflow-composer-source.md). Для покрытия действуют [уточнения владельца](../../../notes/workflow-composer-source.md), для эскалации — решения в разделе Notes ниже. Исходные ID обозначают стори, а E02-REQ — отдельные проверяемые требования внутри них.

### 2.1 — Уровни брифинга

- **E02-REQ-01** — Composer shall offer three Enrich interview depths covering 1–3 questions, 5–7 questions, or all identified edge cases.
- **E02-REQ-02** — WHEN Enrich conducts the interview, Composer shall direct its questions to the user or the AI panel according to the respondent setting.

### 2.2 — Движок планирования

- **E02-REQ-03** — Composer shall offer a plain Markdown plan, BMAD, OpenSpec, SpecKit and Superpowers as Plan engines.
- **E02-REQ-04** — WHEN the user selects plain Markdown, Plan shall produce `plan.md`.
- **E02-REQ-05** — WHEN Plan uses an SDD framework, the executor shall load that framework’s system prompts for planning.

### 2.3 — Фаза System Design

- **E02-REQ-06** — WHEN Mermaid is enabled, Architect shall produce architectural diagrams in Mermaid format.
- **E02-REQ-07** — WHEN architectural review is enabled, the architecture reviewer shall evaluate the design against the project’s architectural knowledge base.
- **E02-REQ-08** — WHEN mandatory human approval is enabled for Architect, Composer shall wait for human acceptance before advancing beyond Architect.

### 2.4 — Настройка тестирования и статического анализа

- **E02-REQ-09** — WHEN Test-First is enabled for an implementation, the executor shall write the story’s tests before Build.
- **E02-REQ-10** — WHEN post-code test generation is enabled, Verify shall generate the story’s tests after Build.
- **E02-REQ-11** — WHEN control flow mapping is enabled, the executor shall produce a control flow graph of conditional branches for test design.
- **E02-REQ-12** — Composer shall let the user enable mutation testing for the project language.
- **E02-REQ-13** — WHEN mutation testing is enabled, Verify shall run the selected mutation checks.
- **E02-REQ-14** — Composer shall offer Verify commands from the active project’s registry by language and check purpose.
- **E02-REQ-15** — WHEN Verify runs a selected check, the executor shall invoke its registered command in the task’s worktree.
- **E02-REQ-16** — IF an enabled test or linter returns a nonzero exit code, THEN the executor shall block Review for that story regardless of Verify’s output gate.
- **E02-REQ-17** — WHEN a blocked story has corrections available, the executor shall return it to Build for correction and repeat the enabled checks.
- **E02-REQ-18** — WHEN tools measure code and branch coverage, Composer shall include their actual values in the task report for every preset.
- **E02-REQ-19** — Composer shall determine transitions independently of coverage percentages.
- **E02-REQ-49** — WHEN implementation or testing requires missing tools or dependencies, the executor shall install them for the task before their first use.
- **E02-REQ-50** — IF an enabled check lacks a registered command, THEN the executor shall prepare a working invocation for that check in the task environment.

### 2.5 — Глубокое ревью и метрики качества

- **E02-REQ-20** — Composer shall let the user assign a judge to each phase’s output using the configured gate mode.
- **E02-REQ-21** — Composer shall let the user select at most one automatic code Review trigger, either code completion or a pre-commit hook.
- **E02-REQ-22** — Composer shall let the user select Security, Correctness, Test Completeness and Architecture Compliance reviewers independently.
- **E02-REQ-23** — WHEN security analysis is enabled, Verify shall run the selected project SAST or DAST checks.
- **E02-REQ-24** — WHEN Architecture Compliance reviews code, the reviewer shall compare it with the architecture identified by the Code Researcher.
- **E02-REQ-25** — Composer shall let the user configure thresholds for cyclomatic complexity, cognitive complexity, duplication and CRAP.
- **E02-REQ-26** — WHEN a quality threshold applies, Composer shall compare the measured value against that threshold.
- **E02-REQ-27** — WHEN Adversarial review is enabled, the adversarial agent shall challenge reviewer findings to identify false positives.
- **E02-REQ-28** — Review shall consolidate reviewer findings into a Pass or Reject decision.
- **E02-REQ-29** — IF Review confirms a code defect, THEN the executor shall return the affected story to Build within its correction allowance.
- **E02-REQ-30** — Composer shall let the user configure the required number of consecutive clean reviews per story, defaulting to two.
- **E02-REQ-31** — WHEN Review confirms a defect, the executor shall reset that story’s consecutive clean review count.
- **E02-REQ-51** — WHEN a measured quality metric exceeds its threshold, Composer shall submit the finding to the agent or human specified by the review settings.
- **E02-REQ-52** — Composer shall offer a separate agent verdict setting for quality threshold exceedances with Pass as the default and Reject as the alternative.
- **E02-REQ-53** — WHEN an agent reviews a threshold exceedance, the agent shall apply the preset verdict to that finding.
- **E02-REQ-54** — WHEN a human reviews a threshold exceedance, Composer shall present the measurement and threshold for the human’s Pass or Reject decision.
- **E02-REQ-55** — WHEN code completion triggers Review, the executor shall start Review after the story completes its enabled Verify checks successfully.
- **E02-REQ-56** — WHEN the selected pre-commit hook fires, the executor shall run Review subject to the story’s enabled Verify checks.
- **E02-REQ-57** — WHEN coding ends with Review enabled and neither automatic trigger selected, Composer shall offer the user a review of the task.
- **E02-REQ-58** — IF the selected hook has not triggered Review by task completion, THEN Composer shall offer the pending review to the user.
- **E02-REQ-59** — WHEN the user accepts the offered review, the executor shall run Review with the configured reviewers and rules.
- **E02-REQ-60** — WHEN the user declines the offered review with neither automatic trigger selected, Composer shall start generating the task report immediately.
- **E02-REQ-61** — WHEN the user declines the offered Review and task-level Approve applies, Composer shall require human acceptance before moving the task to Done.

### 2.6 — Матрица эскалации

- **E02-REQ-32** — IF another Build correction would exceed the allowed attempts, THEN the executor shall pause the task for a human decision.
- **E02-REQ-33** — WHEN the user chooses further Build corrections, Composer shall offer the original launch allowance as the default at every pause.
- **E02-REQ-34** — Composer shall let the user change the number of additional attempts before confirming.
- **E02-REQ-35** — WHEN the user grants additional attempts, the executor shall resume corrections for the affected story within that allowance.
- **E02-REQ-36** — WHILE corrections await a decision, Composer shall offer a return to Architect only if the task launch configuration enabled Architect.
- **E02-REQ-37** — WHEN the user chooses that return, the executor shall resume the affected story at Architect.
- **E02-REQ-38** — WHEN an enabled DDD Core rule matches a change, Composer shall request human acceptance at the task’s common Approve.
- **E02-REQ-39** — WHEN human confirmation of security findings is enabled, Composer shall retain scanner signals for common Approve even if Review dismisses them.
- **E02-REQ-40** — WHEN human confirmation of security findings is disabled, Composer shall exclude dismissed scanner signals as reasons for common Approve.
- **E02-REQ-41** — WHEN human acceptance of contract changes applies, Composer shall submit every inter-task contract change at common Approve for the task that made it.

### 2.7 — Редактор промптов и Автокоммит

- **E02-REQ-42** — Composer shall let the user edit each agent role’s system prompt, including executor and reviewer prompts, in the inspector.
- **E02-REQ-43** — WHEN the user saves a prompt revision, Composer shall retain that role’s prompt versions in SQLite.
- **E02-REQ-44** — WHEN invoking a role, the executor shall use its configured system prompt.
- **E02-REQ-45** — Composer shall let the user enable or disable automatic commits in the workflow completion settings.
- **E02-REQ-46** — WHEN preparing an automatic commit, Composer shall generate its message using Conventional Commits.

### 2.8 — Автокоммит по результатам завершения задачи

- **E02-REQ-47** — WHEN a task completes successfully with automatic commit enabled, Composer shall commit the task’s changes according to its completion settings.
- **E02-REQ-48** — WHEN a task completes with automatic commit disabled, Composer shall finish without creating an automatic commit.

## Story Coverage Matrix

Утверждённый порядок начинается с маршрута от команды Verify через Review до исправления или общей приёмки. В последнем столбце указаны непосредственные зависимости. Номер стори сохраняется независимо от позиции в очереди.

| Карточка | Требования E02-REQ | После каких стори |
| --- | --- | --- |
| [2.4 — Тестирование и статический анализ](tickets/story-тестирование-и-статический-анализ.md) | 09–19, 49–50 | 7.2, 0.2, 0.3 |
| [2.5 — Глубокое ревью и метрики качества](tickets/story-глубокое-ревью-и-метрики-качества.md) | 20–31, 51–61 | 2.4, 7.3 |
| [2.6 — Матрица эскалации](tickets/story-матрица-эскалации.md) | 32–41 | 2.4, 2.5 |
| [2.1 — Уровни брифинга](tickets/story-уровни-брифинга.md) | 01–02 | 7.2 |
| [2.2 — Движок планирования](tickets/story-движок-планирования.md) | 03–05 | 7.2 |
| [2.3 — Фаза System Design](tickets/story-system-design.md) | 06–08 | 7.2, 0.1 |
| [2.7 — Редактор промптов и Автокоммит](tickets/story-редактор-промптов-и-автокоммит.md) | 42–46 | 7.3 |
| [2.8 — Автокоммит по результатам завершения задачи](tickets/story-автокоммит-по-результатам-завершения-задачи.md) | 47–48 | 2.7, 0.2 |

## Done when

### От команды проекта до исправления стори (2.4, 2.6)

1. В реестре 0.3 назначить одному языку разные тестовые команды в проектах А и Б. В проекте А выбрать его команду тестов и линтер. Включить Build, Verify и Review для задачи с двумя стори. Проверку результата Verify поставить в Off.
2. Первую стори провести через Review. Во второй стори вернуть код 1 из тестов при успешном линтере. По вызовам проверить команду проекта А и рабочую папку задачи. Следующий вызов для второй стори — Build. Первая сохраняет результат. Повторить с успешными тестами и кодом 1 у линтера.
3. После исправления получить код 0 от обеих команд. При отсутствии других замечаний вторая стори переходит в Review. Пусть инструмент измерил 74% покрытия кода и 51% веток. Сверить оба числа с `summary_report.md`. Повторить с другими измерениями и теми же кодами выхода. Переход тот же, поля целевого процента в настройках нет.
4. В отдельном запуске сохранять ошибку до исчерпания лимита. Проверить паузу и варианты продолжения по сценариям ниже.

Для проверки подготовки окружения взять проект без установленных зависимостей сборки и тестов и без команды для включённой тестовой проверки. Запустить задачу в режиме TDD. К первой операции, которой нужен соответствующий инструмент, исполнитель устанавливает его и подготавливает рабочую команду. Проверить, что сборка и тесты действительно запустились в worktree и Verify получил код выхода тестов. Если тесты падают, применяется тот же возврат в Build, что и в шаге 2.

### Решения на паузе и общая приёмка (2.6)

Повторить этот сценарий с двумя конфигурациями запуска.

| Architect при запуске задачи | Что проверить на паузе 2.6 |
| --- | --- |
| Включён | Пользователь может продолжить исправление кода или выбрать возврат в Architect. При выборе возврата следующей выполняется фаза Architect для затронутой стори. |
| Выключен | Доступно продолжение исправления кода. Выбрать возврат в Architect нельзя. |

Для проверки дополнительных попыток задать при запуске лимит в 10 циклов исправления. Воспроизводить одну и ту же ошибку, пока не исчерпаны все 10 циклов. На паузе Composer предлагает ещё 10 попыток. Следующий цикл начинается только после решения пользователя. Проверить два варианта из этой паузы.

| Выбор пользователя | Ожидаемый результат при сохраняющейся ошибке |
| --- | --- |
| Подтвердить предложенные 10 | Исполнитель делает ещё 10 попыток и снова запрашивает решение. Всего выполнено 20 попыток. |
| Изменить число на 3 и подтвердить | Исполнитель делает ещё 3 попытки и снова запрашивает решение. Всего выполнено 13 попыток. На новой паузе по умолчанию снова предложено 10. |

Для проверки правила «затронут DDD Core» запустить задачу с двумя стори, включённым Build и условным Approve. Выбрать изменение DDD Core как единственное условие вызова человека, проверки фаз настроить без ручного участия. Первая стори меняет Core и успешно завершает свой цикл, пока вторая ещё выполняется. До завершения второй стори запрос приёмки отсутствует. Когда вторая также успешно завершит цикл, человек получает один запрос Approve по всей задаче. В контрольном запуске с теми же настройками обе стори меняют только код вне Core и завершаются без запроса Approve.

Для проверки правила безопасности выполнить два запуска с условным Approve. В обоих сканер выдаёт один и тот же сигнал, ревью признаёт его ложным срабатыванием, все стори успешно завершают свои циклы. Другие условия вызова человека не срабатывают.

| Подтверждение находок безопасности человеком | Ожидаемый результат |
| --- | --- |
| Включено | Пользователь получает один запрос на общую приёмку задачи в Approve, даже при заключении ревью о ложном срабатывании. |
| Выключено | Задача завершается без запроса Approve по этому сигналу. |

Для проверки правила об изменении контракта выбрать для задачи условный Approve человеком при изменениях контракта между задачами. В первой стори добавить необязательное поле в ответ, которым пользуется другая задача. Другие условия приёмки не срабатывают. После успешного завершения всех стори пользователь получает один запрос Approve по задаче, в которой внесена правка. Повторить с удалением обязательного поля. В обоих запусках результатом служит общая приёмка соответствующей задачи.

### Проверки настроек владельцем

**Превышение порога в 2.5.** Задать порог CRAP 15 и получить значение 18 при успешных тестах и линтере. Один и тот же результат проверить в трёх запусках.

| Кто решает | Что проверить |
| --- | --- |
| Агент, настройка по умолчанию | Для превышения агент выдаёт `Pass`. Если других находок нет, прогон считается чистым. Если отдельно подтверждён дефект кода, он возвращает стори в Build. |
| Агент, пользователь заранее выбрал `Reject` | Для того же превышения агент выдаёт `Reject`. Прогон прерывает серию чистых ревью. |
| Человек | Пользователь видит измерение 18 и порог 15, затем сам выбирает `Pass` или `Reject`. В Hybrid после агентного `Pass` результат передаётся человеку по правилам 7.1. |

**Запуск Review в 2.5.** Включить Build, Verify и Review. Пройти каждую строку с успешным Verify. После отказа от ревью проверить отдельно начало формирования отчёта и момент перехода задачи в Done.

| Настройки и событие | Ожидаемый результат |
| --- | --- |
| Выбрать автозапуск после кода, затем переключиться на `pre-commit` | В сохранённых настройках активен только последний выбор. При переключении в обратную сторону активен только запуск после кода. Можно отключить оба варианта. |
| Выбран запуск после кода | Review запускается автоматически, как только пройдены включённые проверки Verify. Ручной коммит для запуска не требуется. |
| Выбран `pre-commit`, хук сработал | Хук запускает настроенное ревью. По завершении задачи предложение повторить уже выполненное ревью отсутствует. |
| Выбран `pre-commit`, но хук не активирован или не сработал | По завершении работы над задачей пользователь получает предложение запустить оставшееся ревью. Проверить в том числе с выключенным автокоммитом. |
| Оба варианта выключены, пользователь принял предложение | По завершении работы над задачей Composer предлагает ревью. После согласия запускаются настроенные проверки Review. |
| Оба триггера выключены, пользователь отказался от Review, Approve выключен | Сразу начинается формирование `summary_report.md`. Вызовов ревьюеров и записи о чистом прогоне нет. После настроенных действий завершения задача переходит в Done без запроса приёмки. |
| Повторить тот же отказ с включённым Approve | Отчёт начинает формироваться сразу. Пользователь получает один общий запрос Approve. Даже при готовом отчёте задача ждёт приёмки. После принятия человеком выполняются настроенные действия завершения и задача переходит в Done. |

**Остальные настройки**

| Стори | Действие | Что должно быть видно |
| --- | --- | --- |
| 2.1 — Бриф | Провести короткий бриф с человеком, средний с AI-консилиумом и глубокий с заранее известным пограничным случаем. | В Enrich вопросы получает выбранный респондент. В первом запуске задано 1–3 вопроса, во втором 5–7. Глубокий бриф охватывает пограничный случай. |
| 2.2 — Plan | Выполнить один запрос с простым планом, затем по одному разу с каждым из четырёх фреймворков. | В первом запуске создан `plan.md`. Во входе планировщика остальных запусков виден системный промпт соответствующего фреймворка. |
| 2.3 — Architect | Включить Mermaid, выбрать проверку архитектуры в Hybrid и обязательное согласование. Повторить с одной агентной проверкой, отключив обязательное согласование человеком. | Результат содержит диаграмму. Ревьюер сверяет дизайн с правилами проекта. В Hybrid после принятия агентом следующий этап ждёт человека. В Agent достаточно принятия ревьюером. |
| 2.4 — Настройки тестов | Взять функцию с двумя исходами условия. Запустить TDD с CFG, затем Post-code с генерацией тестов в Verify. В одном запуске включить мутационную проверку. | В TDD тесты созданы до Build, на карте видны оба исхода. В Post-code тесты созданы после реализации. Результат выбранной мутационной проверки доступен в запуске, где она включена. |
| 2.5 — Ревью | После успешного Verify включить Immediate, четырёх ревьюеров и Adversarial. Дать ревьюерам ложный сигнал и отдельно воспроизводимый дефект. Сравнить значения метрик с настроенными порогами. | В консолидированном решении видны отсеянный сигнал и подтверждённый дефект. Последний возвращает стори в Build. При стандартном N=2 последовательность «чисто, дефект, чисто» требует ещё одного чистого прогона. |
| 2.7 — Редактор | Сохранить две разные версии промпта ревьюера и отдельный промпт исполнителя. Заново открыть настройки и запустить обе роли. | В SQLite сохранены обе версии ревьюера. Каждая роль получает свой настроенный текст. |
| 2.8 — Завершение | Запустить задачу с изменениями в двух стори и активным Approve. Проверить историю Git после первой стори, на паузе Approve и после принятия. Повторить с выключенным автокоммитом. | При включённом автокоммите коммит появляется только после приёмки всей задачи. Сообщение соответствует Conventional Commits. При выключенном история коммитов на завершении не меняется. Оба завершённых запуска формируют отчёт. |

## Notes

- Decision: 2026-12-09. Владелец утвердил 61 требование эпика и оформление восьми карточек с исходными ID 2.1–2.8. Карточки и предложенный порядок переданы на отдельное согласование.

- Decision: 2026-12-09. В 2.4 исполнитель устанавливает инструменты и зависимости, необходимые для реализации и тестов, в том числе когда команда включённой проверки ещё не настроена.
- Decision: 2026-12-09. В 2.5 превышение порога решает назначенный настройками ревью агент или человек. Пользователь заранее выбирает вердикт агента для таких превышений. Значение по умолчанию — `Pass`.
- Decision: 2026-12-09. В 2.5 автозапуск после кода и по `pre-commit` взаимоисключающие. Если автоматическое ревью не запускалось из-за неактивного хука или отсутствия выбранного триггера, Composer предлагает его по завершении задачи. Если оба триггера выключены и пользователь отказался, Composer сразу строит отчёт.
- Decision: 2026-12-09. После отказа от предложенного Review выбранный общий Approve остаётся обязательным. Для перехода задачи в Done требуется её принятие человеком.

- Decision: 2026-12-09. Для стори 2.6 владелец подтвердил, что после исчерпания лимита исправлений возврат в Architect доступен только при включённой фазе Architect на момент запуска задачи.
- Decision: 2026-12-09. При продолжении исправлений в Build пользователь разрешает дополнительные циклы. По умолчанию предлагается число циклов из настроек запуска задачи. Пользователь может изменить это число перед подтверждением.
- Decision: 2026-12-09. Для стори 2.6 владелец подтвердил, что по правилу «затронут DDD Core» человек принимает решение на общем Approve задачи после успешного завершения циклов всех стори.
- Decision: 2026-12-09. Если для находок безопасности включено подтверждение человеком, сигнал сканера служит основанием для общей приёмки в Approve, даже когда ревью признало его ложным.
- Decision: 2026-12-09. Если для задачи выбран Approve человеком, на её общую приёмку выносятся любые внесённые в этой задаче изменения контрактов между задачами, в том числе добавление необязательного поля.

- Decision: 2026-12-09. Агент-представитель владельца подтвердил покрытие всех 61 ранее утверждённых требований и утвердил восемь карточек. Порядок реализации: 2.4 → 2.5 → 2.6 → 2.1 → 2.2 → 2.3 → 2.7 → 2.8. Сначала проверяются блокировка Review, вердикт и эскалация. Редактор задаёт параметры автокоммита до проверки завершения. Независимые настройки брифа, плана и дизайна используют инспектор 7.2. Непосредственные зависимости указаны в матрице выше. Приёмка относится к постановке задач.

## References

[Карта инициативы](../../initiative-workflow-composer.md) · [ТЗ](../../../../docs/workflow-composer-source.md) · [Уточнения](../../../notes/workflow-composer-source.md)
