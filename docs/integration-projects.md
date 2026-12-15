# Проекты, задачи и Git

Модули принимают один объект `Store(db_path)` из `wf_composer.store`. Каждый вызов `store.connect()` открывает новое соединение SQLite с `sqlite3.Row`, внешними ключами, WAL и таймаутом ожидания записи. Вызывающий закрывает соединение. Контекст `with store.transaction() as con` открывает отдельное соединение с `BEGIN IMMEDIATE`, подтверждает изменения при успехе и закрывает соединение. Реестр запусков и курсор событий принадлежат Engine.

| Функция из `wf_composer.projects` | Результат |
|---|---|
| `open_project(store, path, *, key=None, name=None, timezone='', init_git=False)` | Проект с полями `id, path, key, name, timezone, available, git_initialized, needs_git_init, git_error`. Пустой timezone означает системный часовой пояс. Для недоступной папки available=false. Ошибка чтения Git записывается в git_error. При согласии на Git передать `init_git=True`. |
| `get_project(store, project_id)`, `list_projects(store)` | Проект или список проектов. |
| `create_task(store, project_id, prompt, *, slug=None)`, `get_task(store, task_id)`, `list_tasks(store, project_id)` | Задача или список задач с `id, project_id, number, slug, prompt, branch, base_branch, base_sha, worktree`. Поля Git до подготовки равны null. |
| `set_command(store, project_id, language, purpose, argv)`, `list_commands(store, project_id)` | Запись или список записей с `project_id, language, purpose, argv`. Аргументы передаются списком строк. |

| Функция из `wf_composer.git_ops` | Результат |
|---|---|
| `repo_status(path)`, `initialize_repo(path)` | `{initialized, branch, branches, head}`. |
| `prepare_worktree(store, task_id, base_branch=None, *, init_git=False, allow_empty_commit=False, run_id=None)` | `{worktree, branch, base_branch, base_sha}`. Исполнитель использует абсолютный `worktree` как cwd и сохраняет SHA в снимке запуска. |
| `task_tree(store, task_id, *, run_id=None)`, `task_file(store, task_id, path, *, run_id=None)` | `{available, files}` с относительными путями и `{path, content}` для отдельного файла. |
| `task_diff(store, task_id, path=None, *, run_id=None)` | `{available, empty, diff, files, base_sha}`. |
| `check_run_workspace(store, task_id, run_id, workspace, *, snapshot=False)` | Проверяет путь, репозиторий, ветку и исходный HEAD запуска. При `snapshot=True` возвращает `{head, tree}` для файлов поставки. |
| `finish_delivery(store, task_id, *, success, auto_commit, merge=False, message=None, run_id=None, expected_snapshot=None)` | `{status, commit, merged}`. Движок передаёт проверенный снимок. Перед коммитом проверяются родитель и точный идентификатор дерева во временном индексе. Слияние направлено в сохранённую базовую ветку. |

`GitDecisionRequired(ValueError)` содержит `code` для решения пользователя. При отсутствии Git предложить `init_git`, при отсутствии коммитов — `empty_commit`. Для продолжения передать соответствующий аргумент в `prepare_worktree`. При `delivery_blocked` запрещённый путь в изменениях останавливает автокоммит до изменения HEAD. При `worktree_mismatch`, `merge_conflict` или `merge_blocked` показать причину и сохранить результат работы.

Внешние ключи соседних модулей могут ссылаться на `projects.id TEXT` и `tasks.id TEXT`. Текстовый `tasks.project_id` ссылается на `projects.id`. Передайте строковый run_id из Engine во все операции Git данного запуска. Возобновление того же run_id проверяет сохранённый worktree. Новый запуск той же задачи получает независимый worktree. Без run_id подготовка использует стабильную привязку задачи по умолчанию, просмотр и поставка выбирают последнее подготовленное дерево. Конфигурация фаз и снимки запуска хранятся в таблицах соответствующих модулей.
