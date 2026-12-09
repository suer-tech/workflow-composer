# Browser — исходная 3.2

Сервер создаёт один BrowserService на процесс и закрывает его при остановке. Конфигурация origin поступает из доверенных настроек сервера. Для интерфейса администратора нужен точный origin с портом. Сервис разрешает документацию по явным HTTPS origin, собственное приложение по числовому loopback-адресу. Списки разрешений по умолчанию пусты.

~~~python
BrowserService(store, *, composer_origin, documentation_origins=(), application_origins=(), timeout_ms=10000)
service.browser_use(run_id, story_id, action_id, action) -> dict
service.history(run_id, story_id, *, after=0, limit=100) -> list[dict]
service.frame(run_id, story_id, cursor) -> bytes | None
service.close() -> None
~~~

action_id — стабильный ключ логической операции. run_id, story_id и action_id — непустые строки. Повтор того же запроса возвращает сохранённый результат. Повтор с изменённой нагрузкой вызывает ValueError. Идентификаторы задаёт исполнитель. HTTP предоставляет только чтение истории и кадров с фильтрами запуска и стори.

~~~json
{"op":"navigate","target":"app","url":"http://127.0.0.1:3100/"}
~~~

target равен docs или app и указывается в каждом действии. Поддержаны navigate(url), read(selector), click(selector), fill(selector,value), inspect(selector). read возвращает текст, inspect — текст и прямоугольник в CSS-пикселях. В docs доступны только navigate, read и inspect. Необязательный screenshot по умолчанию true.

Запись содержит cursor (int), run_id, story_id, action_id, action, status (running, ok, error, interrupted), result (объект), error (строка либо null), frame_available (bool), missing_frame (bool). При старте BrowserService получает эксклюзивную блокировку SQLite и переводит оставшиеся running в interrupted. Повторный запуск Build запрашивает у оператора наблюдаемый результат прерванного действия. Клиент читает новые страницы по последнему cursor и отдельно обновляет известные running по их курсорам. Для восстановления всей истории передают after=0. frame выдаёт PNG только по точному совпадению запуска, стори и курсора. Для HTTP картинка передаётся с Content-Type image/png.

Для общей ленты запуска history(run_id, None) возвращает все стори. Курсор уникален во всей базе. close_story(run_id, story_id) освобождает оба живых контекста по завершении стори. Снимки остаются доступны. На старте процесса порт административного origin исключается для обоих типов целей. Redirect требует отдельного navigate сразу к разрешённому конечному URL. Сервис блокирует WebSocket и service worker. Нужны пакет playwright (поддержка route_web_socket) и установленный Chromium (python -m playwright install chromium).

При восстановлении Build после остановки процесса оператор сначала подтверждает retry в решении interrupted. Если у сохранённого браузерного действия неизвестен результат, движок возвращает решение browser_interrupted. В details.action приходит запись ленты с прежним action_id. Через POST /api/runs/{run_id}/decisions отправляют текущие decision_id и revision, action «answer» и args.answer с наблюдаемым результатом. Агент получает его в поле observation ответа инструмента, запись остаётся interrupted. Восстановление читает сохранённые действия и не вызывает повторный клик.

Движок вызывает close_story перед переходом от последнего шага соответствующей стори. Пока стори ожидает отложенный Review, контекст сохраняется на случай возврата в Build. При решении stop во время восстановления освобождаются контексты всех стори запуска. Новая итерация после Approve → rework начинает взаимодействие с нового navigate.
