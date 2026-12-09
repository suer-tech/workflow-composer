# План и доказательства по схеме и пресетам

## План реализации

1. Сверить восемь фаз, зависимости и заводские значения с карточками, мемлогами эпиков и handoff. Опубликовать форму v1 и имена настроек для инспектора и исполнителя.
2. Реализовать заводские графы 1.1–1.3, независимую нормализацию для 1.4–1.5 и 7.3 в `wf_composer/config.py`. При сохранении оставить флаги всех восьми фаз. При исполнении вычислять доступность зависимых фаз из состояния Build.
3. Для 2.1–2.7 валидировать поля обеих ролей, движки, режимы, триггеры, пороги и настройки завершения. Отразить обязательный Hybrid Architect в Deep, условный DDD Core Approve и постоянное формирование отчёта.
4. Проверить контракт на заводских графах и на испорченных входных данных. Проверить SQLite и Router по интеграционным тестам владельца этих модулей. Для приёмки 7.2–7.3 сверить реальную диспетчеризацию выбранных моделей и запуск приложения через интерфейс.

## Покрытие компонента

| Исходная стори | Проверяемый результат |
| --- | --- |
| 1.1 | Fast включает ровно пять фаз, short, plan.md, test + lint, immediate и два чистых прогона. |
| 1.2 | Standard сохраняет те же пять фаз, medium, code_research, bmad, post_code. |
| 1.3 | Deep включает восемь фаз, edge_cases, Hybrid Architect с обязательным решением, Mermaid, TDD/CFG, mutation/SAST/complexity, четыре роли и adversarial. Условный общий Approve включается только по ddd_core. |
| 1.4, 1.5, 7.3 | Выбор пресета и нормализация создают независимую копию. Сохраняются флаги, настройки, модели обеих ролей, условия, лимиты и флаг автокоммита. Нарушение порядка, незнакомый пресет и неверные типы дают ValueError. |
| 2.1, 2.2, 2.3 | Depth, respondent, пять движков Plan, Mermaid и настройки gate. |
| 2.4 | TDD/Post-code, выбор языка, назначений и CFG. Числовой порог покрытия отклоняется. |
| 2.5 | Взаимоисключающие значения trigger, отдельные роли, adversarial, число чистых прогонов ≥1, четыре порога, default pass по превышению. На входах проверены NaN, infinity, дубликат, отрицательный порог и процент >100. |
| 2.6 | Нулевой лимит исправлений допустим. Отрицательный и булев лимиты отклоняются. Провалы в Build и фактические триггеры приёмки проверяет движок. |
| 2.7 | Фазы допускают модели исполнителя и судей. Автокоммит отделён от отчёта. Версии текстов промптов хранятся отдельно в SettingsService. |

## Результаты

`python -m unittest discover -s tests -p "test_config*.py" -v` — 12 успешных тестов в ходе проверки компонента. Из них семь тестов schema, три Router и два SQLite. В том числе два сохранённых запуска не влияют друг на друга, конкурентные версии переживают повторное открытие, недействительное предложение Auto сохраняет выбор. Тесты Python проверяют граф и локальные границы компонентов. Сквозная приёмка с реальными CLI, человеческими решениями, интерфейсом и отчётом закрывается оркестратором. Статусы карточек сохранены.

[Схема и разрешённые значения](settings-schema.md) · [Интеграционный API](integration-settings.md) · [Тесты схемы](../tests/test_config_schema.py)

## Повторная проверка 9 декабря 2026 года

В 13 исходных карточках перечислена 91 ссылка на требования. Соседние с карточками планы сохраняют исходные ID. Область доказательств каждого плана ограничена указанным сценарием.

| Стори | План | Требований в карточке |
| --- | --- | ---: |
| 1.1 | [Легкий (Fast Track)](../_bmad-output/initiative-workflow-composer/tickets/epic-presets/tickets/story-fast-track-plan.md) | 5 |
| 1.2 | [Средний (Standard SDD)](../_bmad-output/initiative-workflow-composer/tickets/epic-presets/tickets/story-standard-sdd-plan.md) | 6 |
| 1.3 | [Сложный (Deep Engineering)](../_bmad-output/initiative-workflow-composer/tickets/epic-presets/tickets/story-deep-engineering-plan.md) | 9 |
| 1.4 | [Кастом (Конструктор)](../_bmad-output/initiative-workflow-composer/tickets/epic-presets/tickets/story-custom-plan.md) | 3 |
| 1.5 | [Авто (Router Agent)](../_bmad-output/initiative-workflow-composer/tickets/epic-presets/tickets/story-router-agent-plan.md) | 4 |
| 2.1 | [Уровни брифинга](../_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/tickets/story-уровни-брифинга-plan.md) | 2 |
| 2.2 | [Движок планирования](../_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/tickets/story-движок-планирования-plan.md) | 3 |
| 2.3 | [Фаза System Design](../_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/tickets/story-system-design-plan.md) | 3 |
| 2.4 | [Тестирование и статический анализ](../_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/tickets/story-тестирование-и-статический-анализ-plan.md) | 13 |
| 2.5 | [Глубокое ревью и метрики качества](../_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/tickets/story-глубокое-ревью-и-метрики-качества-plan.md) | 23 |
| 2.6 | [Матрица эскалации](../_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/tickets/story-матрица-эскалации-plan.md) | 10 |
| 2.7 | [Редактор промптов и Автокоммит](../_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/tickets/story-редактор-промптов-и-автокоммит-plan.md) | 5 |
| 7.3 | [Сохранение конфигурации](../_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/tickets/story-сохранение-конфигурации-plan.md) | 5 |

- `python -m pytest -q tests/test_config_schema.py tests/test_config_router.py tests/test_config_storage.py` — 14 тестов и 70 подтестов прошли. Проверены все 30 сочетаний глубины, респондента и движка, неполный ответ адаптера, недопустимый NUL в имени модели, независимость шаблонов и конкурентные версии.
- `python -m pytest -q tests/test_config_launch.py tests/test_ui_graph.py` — пять сценариев Chromium прошли. В тесте обычного запуска через управляемый адаптер Auto вернул предложение до создания запуска. Отредактированный OpenSpec, инструкции и модели исполнителя и судьи поступили в соответствующие вызовы, Hybrid дождался решения, отчёт появился в рабочем проекте.
- Матрица [общей приёмки](implementation-acceptance.md) и [протокол живого CLI](live-acceptance.md) дополняют эти проверки. Компонентный прогон не устанавливает результат каждой из 91 ссылки на требования.

## Итоговая проверка настроек и аналитики

`python -m pytest -q tests/test_config_schema.py tests/test_config_router.py tests/test_config_storage.py tests/test_config_launch.py tests/test_ui_graph.py tests/test_analytics.py tests/test_analytics_ui.py` — 36 тестов и 86 подтестов прошли за 45,31 с при `GIT_CONFIG_COUNT=0`. Тесты запуска и интерфейса использовали Chromium и локальный HTTP-сервер. Расход и ответы модели в этих сценариях задавал управляемый адаптер. При первом запуске во время параллельных изменений проверка сохранения инструкций трёх судей получила «Не сохранено». На обновлённом дереве этот сценарий прошёл отдельно и в полном повторе указанной команды.

В 13 планах из таблицы и в [плане исходной 3.4](../_bmad-output/initiative-workflow-composer/tickets/epic-usage/tickets/story-дашборд-токенов-и-отчетность-plan.md) записаны проверенные результаты. Планы находятся в `in-review`. Решение о приёмке карточек принимает владелец по общей матрице.


## Финальная проверка участка Amelia, 09.12.2026

При `GIT_CONFIG_COUNT=0` команда `python -m pytest -q tests/test_config_launch.py tests/test_ui_graph.py tests/test_config_storage.py tests/test_config_schema.py tests/test_config_router.py tests/test_browser_build.py` дала 28 passed, 76 subtests passed за 67,67 с.

В Chromium после сохранения и перезагрузки у `Lead QA` и `Lead-QA` сохранились разные тексты версии 1. В запуске через Router каждый судья получил свой текст, у `Lead QA` сохранилась модель `plan-judge`. Проверено имя `__proto__`. Реализация и проверки зафиксированы в 8a7fcda и 07299fa.

Перед Approve новый read потребовал навигации. PNG прежнего клика остался доступен по курсору, повторное действие с тем же ID вернуло сохранённый результат. Приложение зарегистрировало ровно один фактический клик. Исправление жизненного цикла и проверка зафиксированы в 39f997e и f936148.

Дополнительно `tests/test_analytics.py tests/test_analytics_ui.py tests/test_browser.py tests/test_browser_rework.py` дали 23 passed, 8 subtests passed за 26,07 с. После уточнения примера частичной цены отдельный прогон `tests/test_analytics.py` дал 11 passed, 8 subtests passed за 1,78 с.
