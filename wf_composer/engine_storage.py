"""Transactional run records and append-only execution history."""
import json
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from uuid import uuid4

def uid():
    return uuid4().hex

def now():
    return datetime.now(timezone.utc).isoformat()

def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)

@contextmanager
def tx(store):
    with closing(store.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS runs(
    run_id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), project_id TEXT NOT NULL REFERENCES projects(id),
    workspace TEXT NOT NULL, base_sha TEXT, phase TEXT, story_id TEXT, status TEXT NOT NULL,
    revision INTEGER NOT NULL, config_json TEXT NOT NULL,state_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS one_active_run ON runs(task_id) WHERE status IN ('waiting','running')",
    """CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,run_id TEXT REFERENCES runs(run_id),
    task_id TEXT, story_id TEXT, phase TEXT, kind TEXT, payload TEXT NOT NULL, created_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS story_versions(
    digest TEXT PRIMARY KEY, content BLOB NOT NULL) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS calls(call_id TEXT PRIMARY KEY,run_id TEXT REFERENCES runs(run_id),
    task_id TEXT, project_id TEXT,story_id TEXT,phase TEXT,role TEXT,model TEXT,session_id TEXT,status TEXT,
    input_tokens INTEGER,cached_input_tokens INTEGER,output_tokens INTEGER,started_at TEXT,finished_at TEXT,error TEXT)""",
    """CREATE TABLE IF NOT EXISTS engine_decisions(decision_id TEXT PRIMARY KEY, run_id TEXT REFERENCES runs(run_id),
    revision INTEGER NOT NULL, action TEXT, args TEXT)""",
    """CREATE TABLE IF NOT EXISTS run_requests(
    run_id TEXT PRIMARY KEY REFERENCES runs(run_id), action TEXT NOT NULL CHECK(action IN ('pause','stop')))""",
    """CREATE TABLE IF NOT EXISTS engine_hierarchy(task_id TEXT PRIMARY KEY REFERENCES tasks(id),
    revision INTEGER NOT NULL, hierarchy_json TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS calls_run ON calls(run_id)",
    "CREATE INDEX IF NOT EXISTS events_run ON events(run_id,id)",
    "CREATE INDEX IF NOT EXISTS runs_project_latest ON runs(project_id,task_id,created_at DESC)",
    """CREATE INDEX IF NOT EXISTS events_workspace ON events(run_id,id)
       WHERE kind IN ('started','transition','phase_started','phase_completed','review_deferred','waiting','decision')""",
)

def record(db, run_id, state, kind, payload=None):
    item = state['queue'][0] if state['queue'] else {}
    phase, story = item.get('phase'), item.get('story_id')
    if kind == "transition" and item.get("return_from"):
        # Approve can enqueue several Stories. The previous event alone only
        # identifies the first of those returns.
        payload = dict(payload or {}, return_from=item["return_from"])
    stamp = now()
    db.execute("""UPDATE runs SET revision=revision+1,phase=?,story_id=?,status=?,state_json=?,updated_at=?
                WHERE run_id=?""", (phase, story, state['status'], dump(state), stamp, run_id))
    db.execute("""INSERT INTO events(run_id,task_id,story_id,phase,kind,payload,created_at)
                VALUES(?,?,?,?,?,?,?)""",(run_id,state['task']['id'],story,phase,kind,dump(payload or {}),stamp))
    if state.get("factory") and kind in ("ocr_diagnosis","ocr_review","route_proposed","route_checked","route_selected","decision","done"):
        from . import factory_stats
        factory_stats.record(db,run_id,state,kind,payload or {})

def load_run(db, run_id):
    row = db.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
    if row is None:
        raise KeyError(run_id)
    return row, json.loads(row['state_json'])
