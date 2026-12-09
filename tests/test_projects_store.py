import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

from wf_composer.store import Store


class StoreTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "data" / "composer.db"

    def test_connections_and_transaction_rollback(self):
        store = Store(self.path)
        with closing(store.connect()) as first, closing(store.connect()) as second:
            for con in (first, second):
                self.assertIs(con.row_factory, sqlite3.Row)
                self.assertEqual(con.execute("PRAGMA journal_mode").fetchone()[0], "wal")
                self.assertEqual(con.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                self.assertGreater(con.execute("PRAGMA busy_timeout").fetchone()[0], 0)
            with self.assertRaises(sqlite3.IntegrityError), store.transaction() as con:
                con.execute("INSERT INTO projects(id, path, key, name) VALUES ('p','p','P','Project')")
                con.execute("INSERT INTO project_commands VALUES ('missing','py','tests','[]')")
            self.assertIsNone(second.execute("SELECT id FROM projects").fetchone())
            with store.transaction() as con:
                con.execute("CREATE TABLE neighbor(id TEXT REFERENCES projects(id))")
            Store(self.path)
            self.assertEqual(first.execute("SELECT count(*) FROM neighbor").fetchone()[0], 0)

    def test_concurrent_first_open(self):
        barrier = Barrier(8)

        def open_store(_):
            barrier.wait(timeout=10)
            with closing(Store(self.path).connect()) as con:
                return con.execute("SELECT count(*) FROM tasks").fetchone()[0]

        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(list(pool.map(open_store, range(8))), [0] * 8)

    def test_existing_worktree_survives_delivery_migration(self):
        Store(self.path)
        with closing(sqlite3.connect(self.path)) as con, con:
            con.execute("ALTER TABLE task_worktrees DROP COLUMN delivery_commit")
            con.execute("PRAGMA user_version=1")
            con.execute("INSERT INTO projects(id,path,key,name) VALUES ('p','repo','P','Project')")
            con.execute("INSERT INTO tasks(id,project_id,prompt,number,slug) VALUES ('t','p','do',1,'do')")
            con.execute("INSERT INTO task_worktrees VALUES ('t','r','main','base','branch','work')")
        with closing(Store(self.path).connect()) as con:
            row = con.execute("SELECT * FROM task_worktrees").fetchone()
            self.assertEqual(row["base_sha"], "base")
            self.assertIsNone(row["delivery_commit"])
            self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
