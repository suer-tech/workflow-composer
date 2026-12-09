---
title: Встроенный браузерный агент (3.2)
type: feature
ticket: 1
created: '2026-12-09'
status: in-review
review: quick
review_source: pinned
baseline_revision: 'ec6a1b0f6bbb3c946664bebffd07c0176447152d'
route: full
route_source: auto
risk: medium
context: [_bmad-output/initiative-workflow-composer/tickets/epic-browser/epic-browser.md, docs/workflow-composer-source.md, _bmad-output/notes/workflow-composer-source.md, docs/implementation-architecture.md]
---

<frozen-after-approval>

## Intent

**Traces:** E04-REQ-01, E04-REQ-02, E04-REQ-03, E04-REQ-04, E04-REQ-05, E04-REQ-06, E04-REQ-07.

Пользователь выбирает запуск и стори, наблюдает реальные действия Chromium и восстанавливает историю по курсору. Документацию агент читает по разрешённому HTTPS origin, интерфейс проверяет на выбранном локальном origin приложения. Административный порт Composer исключается.

## I/O & Edge-Case Matrix

| ID | Вход | Наблюдаемый результат |
|---|---|---|
| E04-REQ-01 | Навигация к документации | Заголовок и кадр |
| E04-REQ-02 | Кнопка меняет значение | Новый текст и положение элемента |
| E04-REQ-03 | Две стори в нескольких запусках | Выбранная история в порядке действий |
| E04-REQ-04 | Успех и ошибка поиска | Свой исход и снимок |
| E04-REQ-05 | Кадр пропущен | Исход шага и признак пропуска |
| E04-REQ-06 | Разрыв и восстановление | Последующие действия по курсору |
| E04-REQ-07 | Повтор ключа или два подключения | Счётчик кнопки остаётся равным единице |

</frozen-after-approval>

## Code Map

- wf_composer/browser.py — SQLite журнал, жизненный цикл Playwright, чтение истории.
- tests/test_browser.py — две временные сетевые службы, настоящее нажатие, отказ в доступе, история и кадры.
- docs/integration-browser.md — методы для исполнителя и HTTP-слоя.

## Tasks & Acceptance

- [x] Выделить интерфейс сервиса для исполнителя и HTTP.
- [x] Записать намерение до действия, выполнить управляемый шаг, сохранить исход и PNG.
- [x] Проверить повторы, изоляцию и отказ по умолчанию в Chromium.

## Implementation Notes

## Plan Change Log

## Review Triage Log

## Verification

python -m pytest -q tests/test_browser.py




### Проверка участка

2026-12-09. python -m pytest -q tests/test_browser.py — 8 passed. На настоящем Chromium проверены два одновременных экземпляра одного ключа клика, счётчик 0 → 1, координаты, изоляция стори, позднее чтение кадра после закрытия контекста и перезапуска, отсутствующий кадр у успеха и ошибки. Попытки загрузить изображение и пройти HTTP redirect в административный origin дали ноль запросов этому серверу.

Живая навигация через BrowserService на https://docs.python.org/3/library/sqlite3.html вернула заголовок sqlite3, переход к #tutorial и read по «#tutorial h2» вернули Tutorial. Все четыре шага завершились со снимками. Публичный сайт проверялся отдельно от автономной регрессии.

Представитель владельца подтвердил план. Требуется приёмка отображения общей ленты через HTTP-клиент и запуска browser_use из Build.

Продолжение 09.12.2026. tests/test_browser_build.py прошёл за 19,97 с. Управляемый ответ адаптера в реальной фазе Build вызвал navigate и click в Chromium. После 101 дополнительного read монитор показал 105 действий двух стори при незавершённой записи на первой странице. При двух перезагрузках фильтр сохранился, осталось 104 действия выбранной стори и один click. После повторного запуска HTTP-сервера запись другой стори стала interrupted, счётчик обращений к /count остался равен единице. Курсор 2**64 получил HTTP 400 с фильтром и без. Решение browser_interrupted и вызов живого Codex требуют отдельной проверки.

Проверка восстановления 09.12.2026. Команда python -m pytest -q tests/test_browser.py tests/test_browser_build.py завершилась с 11 passed за 36,97 с. Новый тест остановил отдельный процесс HTTP-сервера между подтверждением реального клика страницей Chromium и фиксацией результата в SQLite. Следующий экземпляр через HTTP принял retry, выдал browser_interrupted для нужного action_id и получил наблюдение оператора через answer. Следующий вызов агента получил это наблюдение, запуск завершился с summary_report.md. В истории сохранились navigate (ok) и click (interrupted, без кадра), сервер страницы зарегистрировал ровно один запрос /count. Статус общей приёмки остаётся открытым.

Живая проверка после уточнения встроенной инструкции Build. При WF_LIVE_BROWSER_CODEX=1 и GIT_CONFIG_COUNT=0 команда python -m pytest -qs tests/test_browser_live_codex.py дала 1 passed за 41,89 с. Запуск 20aba3762842459fafd90ed55de94fc4 через gpt-6.2-astra завершился Done. Четыре вызова агента использовали 96 585 входных и 90 выходных токенов. Агент по обычному запросу выполнил navigate, один click и read по h1; наблюдаемый текст равен «1», каждое действие имеет статус ok и PNG-кадр. Контекст сервера закрылся штатно.
