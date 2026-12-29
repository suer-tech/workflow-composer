"""Project registration, task numbering and command profiles."""

from contextlib import closing
import json
import os
from pathlib import Path
import unicodedata
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .git_ops import initialize_repo, repo_initialized


def _text(value, label):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"{label} must be a non-empty string")
    return value.strip()


def _slug(text):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    words = "".join(c if c.isalnum() else " " for c in normalized).split()
    return "-".join(words)[:48].rstrip("-")


def _project_result(row, initialized=None):
    result = {k: row[k] for k in ("id", "path", "key", "name", "timezone")}
    root = Path(result["path"])
    available = root.is_dir()
    error = None
    if initialized is None and available:
        try:
            initialized = repo_initialized(root)
        except (OSError, ValueError) as exc:
            # One damaged checkout must not hide other registered projects.
            error = str(exc)
    return {**result, "available": available, "git_initialized": bool(initialized),
            "needs_git_init": available and not initialized and error is None, "git_error": error}


def default_scaffold(project_mapping):
    """Return original scaffold bytes, including platform-native newlines."""
    config = {k: project_mapping[k] for k in ("key", "name", "timezone")}
    text = {
        ".wf-composer/glossary.md": "# Glossary\n",
        ".wf-composer/config.json": json.dumps(config, ensure_ascii=False, indent=2) + "\n",
    }
    return {path: value.replace("\n", os.linesep).encode("utf-8") for path, value in text.items()}


def _scaffold(root, project):
    metadata = root / ".wf-composer"
    knowledge = metadata / "kb"
    defaults = default_scaffold(project)
    for path in (metadata, knowledge, *(root / name for name in defaults)):
        if path.resolve() != path or path.is_symlink():
            raise ValueError(f"Linked project metadata: {path.name}")
    knowledge.mkdir(parents=True, exist_ok=True)
    for name, content in defaults.items():
        path = root / name
        try:
            with path.open("xb") as file:
                file.write(content)
        except FileExistsError:
            if not path.is_file():
                raise ValueError(f"Expected a regular project file: {path.name}")


def open_project(store, path, *, key=None, name=None, timezone="", init_git=False):
    """Create or reopen a canonical project directory, optionally initializing Git."""
    if not isinstance(path, (str, os.PathLike)) or not str(path).strip():
        raise ValueError("A project directory is required")
    if type(init_git) is not bool:
        raise ValueError("init_git must be a boolean")
    root = Path(path).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    root = root.resolve(strict=True)
    canonical = str(root)
    with store.transaction() as conn:
        row = conn.execute("SELECT * FROM projects WHERE path=?", (canonical,)).fetchone()
        if row is None:
            name = _text(name if name is not None else root.name or "Project", "name")
            if timezone != "":
                timezone = _text(timezone, "timezone")
                try:
                    ZoneInfo(timezone)
                except ZoneInfoNotFoundError as exc:
                    raise ValueError(f"Unknown timezone: {timezone}") from exc
            if key is not None:
                key = _text(key, "key").upper()
                if len(key)>32 or not key.isascii() or not key[0].isalnum() or not key.replace("_","").isalnum():
                    raise ValueError("Invalid project key")
                if conn.execute("SELECT 1 FROM projects WHERE key=?", (key,)).fetchone():
                    raise ValueError("Project key already in use")
            else:
                prefix = "".join(c for c in name.upper() if c.isascii() and c.isalnum())[:16] or "PROJ"
                key = prefix
                suffix = 2
                while conn.execute("SELECT 1 FROM projects WHERE key=?", (key,)).fetchone():
                    key = f"{prefix}{suffix}"
                    suffix += 1
            project_id = str(uuid4())
            conn.execute("INSERT INTO projects(id,path,key,name,timezone) VALUES(?,?,?,?,?)",
                         (project_id, canonical, key, name, timezone))
            row = _require_project(conn, project_id)
        initialized = repo_initialized(root)
        if init_git and not initialized:
            initialized = initialize_repo(root)["initialized"]
        _scaffold(root, row)
        return _project_result(row, initialized)


def _require_project(conn, project_id):
    row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if row is None:
        raise KeyError(project_id)
    return row


def get_project(store, project_id):
    with closing(store.connect()) as conn:
        return _project_result(_require_project(conn, project_id))


def list_projects(store):
    with closing(store.connect()) as conn:
        return [_project_result(row) for row in conn.execute(
            "SELECT * FROM projects ORDER BY name,id")]


def create_task(store, project_id, prompt, *, slug=None):
    """Allocate and persist the next project task number in one transaction."""
    with store.transaction() as conn:
        return insert_task(conn, project_id, prompt, slug=slug)


def insert_task(conn, project_id, prompt, *, slug=None):
    """Also used when a monitoring finding and its task must commit together."""
    _text(prompt, "prompt")
    normalized = _slug(_text(slug, "slug")) if slug is not None else _slug(prompt)
    normalized = normalized or "task"
    project = _require_project(conn, project_id)
    number = project["next_number"]
    task_id = f"{project['key']}-{number}-{normalized}"
    conn.execute("INSERT INTO tasks(id,project_id,prompt,number,slug) VALUES(?,?,?,?,?)",
                 (task_id, project_id, prompt, number, normalized))
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_workflows'").fetchone():
        conn.execute("""INSERT INTO workflow_configs(task_id,config_json)
                        SELECT ?,config_json FROM project_workflows WHERE project_id=?""", (task_id, project_id))
    conn.execute("UPDATE projects SET next_number=? WHERE id=?", (number + 1, project_id))
    return dict(conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())


def get_task(store, task_id):
    with closing(store.connect()) as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise KeyError(task_id)
        return dict(row)


def list_tasks(store, project_id):
    with closing(store.connect()) as conn:
        _require_project(conn, project_id)
        return [dict(row) for row in conn.execute(
            "SELECT * FROM tasks WHERE project_id=? ORDER BY number", (project_id,))]


def set_command(store, project_id, language, purpose, argv, *, replace_argv=None):
    language = _text(language, "language")
    purpose = _text(purpose, "purpose")
    if not isinstance(argv, (list, tuple)) or not argv:
        raise ValueError("argv must be a non-empty argument list")
    if any(not isinstance(arg, str) or "\0" in arg for arg in argv):
        raise ValueError("Invalid command argument")
    _text(argv[0], "executable")
    from .check_safety import validate_args
    validate_args(list(argv))
    with store.transaction() as conn:
        _require_project(conn, project_id)
        if replace_argv is not None:
            current = conn.execute("SELECT argv FROM project_commands WHERE project_id=? AND language=? AND purpose=?",
                                   (project_id, language, purpose)).fetchone()
            if current and json.loads(current[0]) not in (replace_argv, list(argv)):
                return None  # The project setting changed while the replacement was running.
        conn.execute(
            """INSERT INTO project_commands(project_id, language, purpose, argv)
               VALUES(?,?,?,?) ON CONFLICT(project_id,language,purpose)
               DO UPDATE SET argv=excluded.argv""",
            (project_id, language, purpose, json.dumps(argv, ensure_ascii=False)),
        )
    return dict(project_id=project_id, language=language, purpose=purpose, argv=list(argv))


def reset_command(store, project_id, language, purpose, argv):
    """Only remove the exact version the user confirmed."""
    with store.transaction() as conn:
        _require_project(conn, project_id)
        deleted = conn.execute(
            "DELETE FROM project_commands WHERE project_id=? AND language=? AND purpose=? AND argv=?",
            (project_id, language, purpose, json.dumps(argv, ensure_ascii=False)),
        )
        if not deleted.rowcount:
            raise ValueError("Команда уже изменилась. Откройте настройки заново.")
    return {"reset": True}


def list_commands(store, project_id):
    with closing(store.connect()) as conn:
        _require_project(conn, project_id)
        return [{**dict(row), "argv": json.loads(row["argv"])} for row in conn.execute(
            """SELECT * FROM project_commands WHERE project_id=?
               ORDER BY language,purpose""", (project_id,))]
