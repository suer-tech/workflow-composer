"""SQLite connection factory and the schema shared by project-facing services."""

import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path


_PROJECT_SCHEMA = (
    """CREATE TABLE projects (
        id TEXT PRIMARY KEY NOT NULL,
        path TEXT NOT NULL UNIQUE,
        key TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        timezone TEXT NOT NULL DEFAULT 'UTC',
        next_number INTEGER NOT NULL DEFAULT 1 CHECK(next_number > 0)
    )""",
    """CREATE TABLE tasks (
        id TEXT PRIMARY KEY NOT NULL,
        project_id TEXT NOT NULL REFERENCES projects(id),
        prompt TEXT NOT NULL,
        number INTEGER NOT NULL CHECK(number > 0),
        slug TEXT NOT NULL,
        base_branch TEXT,
        base_sha TEXT,
        branch TEXT,
        worktree TEXT,
        UNIQUE(project_id, number)
    )""",
    """CREATE TABLE project_commands (
        project_id TEXT NOT NULL REFERENCES projects(id),
        language TEXT NOT NULL,
        purpose TEXT NOT NULL,
        argv TEXT NOT NULL,
        PRIMARY KEY(project_id, language, purpose)
    )""",
    """CREATE TABLE task_worktrees (
        task_id TEXT NOT NULL REFERENCES tasks(id),
        run_id TEXT NOT NULL,
        base_branch TEXT NOT NULL,
        base_sha TEXT NOT NULL,
        branch TEXT NOT NULL,
        worktree TEXT NOT NULL UNIQUE,
        PRIMARY KEY(task_id, run_id)
    )""",
)


class Store:
    """One file per installation, independent connections per worker."""

    def __init__(self, db_path):
        if str(db_path) == ":memory:":
            raise ValueError("Store requires a file for independent WAL connections")
        self.db_path = Path(db_path).expanduser().resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as con:
            version = con.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                # executescript would implicitly commit the migration mid-transaction.
                for statement in _PROJECT_SCHEMA:
                    con.execute(statement)
                version = 1
            if version == 1:
                con.execute("ALTER TABLE task_worktrees ADD COLUMN delivery_commit TEXT")
                con.execute("PRAGMA user_version=2")
            elif version != 2:
                raise ValueError(f"Unknown Composer database version {version}")

    def connect(self):
        con = sqlite3.connect(self.db_path, timeout=15)
        try:
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA busy_timeout=15000")
            con.execute("PRAGMA foreign_keys=ON")
            # Concurrent first opens can both hold read locks while switching
            # journal modes. SQLite returns BUSY immediately in that case.
            deadline = time.monotonic() + 15
            while True:
                try:
                    mode = con.execute("PRAGMA journal_mode=WAL").fetchone()[0]
                    break
                except sqlite3.OperationalError as exc:
                    if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.02)
            if mode != "wal":
                raise RuntimeError("SQLite could not enable write-ahead logging")
            return con
        except BaseException:
            con.close()
            raise

    @contextmanager
    def transaction(self):
        """Close the connection after either committing or rolling back all writes."""
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            yield con
