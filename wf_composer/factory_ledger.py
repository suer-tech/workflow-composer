"""Durable intake receipts and the local, accepted commit chain for a factory."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import time

from .ocr_source import redact


def install(db):
    from . import factory_stats
    for sql in (
        """CREATE TABLE IF NOT EXISTS factory_events(
            id INTEGER PRIMARY KEY, project_id TEXT, created REAL, delivery TEXT, digest TEXT,
            status TEXT, detail TEXT, check_id INTEGER, task_id TEXT, evidence TEXT, reason TEXT)""",
        "CREATE INDEX IF NOT EXISTS receipts ON factory_events(project_id,delivery,id)",
        "CREATE INDEX IF NOT EXISTS task_evidence ON factory_events(task_id,id)",
        "CREATE INDEX IF NOT EXISTS recent_events ON factory_events(project_id,id)",
        "CREATE INDEX IF NOT EXISTS processing ON factory_events(project_id,evidence,id)",
        """CREATE TABLE IF NOT EXISTS factory_processors(
             project_id TEXT,evidence TEXT,finished TEXT,processor TEXT,PRIMARY KEY(project_id,evidence))""",
        "CREATE TABLE IF NOT EXISTS factory_windows(project_id TEXT PRIMARY KEY, since TEXT)",
        "CREATE TABLE IF NOT EXISTS factory_revisions(project_id TEXT PRIMARY KEY, stamp INTEGER DEFAULT 0)",
        """CREATE TABLE IF NOT EXISTS factory_policies(
            project_id TEXT, revision INTEGER, created REAL, options TEXT, PRIMARY KEY(project_id,revision))""",
        "CREATE TABLE IF NOT EXISTS factory_task_policy(task_id TEXT PRIMARY KEY, revision INTEGER)",
        """CREATE TABLE IF NOT EXISTS factory_fixes(
            project_id TEXT, base TEXT, task_id TEXT, run_id TEXT PRIMARY KEY, created REAL, parent TEXT,
            sha TEXT, tree TEXT, summary TEXT, integrated INTEGER, cleaned INTEGER DEFAULT 0)""",
        "CREATE INDEX IF NOT EXISTS recent_fixes ON factory_fixes(project_id,base,created)",
        "CREATE TABLE IF NOT EXISTS factory_trust(project_id TEXT, scope TEXT, signature TEXT, PRIMARY KEY(project_id,scope))",
        """CREATE TABLE IF NOT EXISTS factory_index(
            project_id TEXT, task_id TEXT PRIMARY KEY, status TEXT, changed REAL, stamp INTEGER)""",
        "CREATE INDEX IF NOT EXISTS active_factory ON factory_index(project_id,status,changed DESC)",
        "CREATE INDEX IF NOT EXISTS changed_factory ON factory_index(project_id,stamp)",
        "CREATE INDEX IF NOT EXISTS completed_factory ON factory_index(project_id,changed DESC)",
        "CREATE INDEX IF NOT EXISTS factory_queue ON factory_tasks(project_id,state)",
        "CREATE INDEX IF NOT EXISTS active_checks ON factory_checks(project_id,status)",
    ):
        db.execute(sql)
    # A revision lookup on idle polls must not scan the archive or deserialize run state.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='wf_idx_runs_insert'").fetchone():
        for table in ("runs","factory_tasks","tasks","factory_checks","factory_settings","factory_controls",
                      "factory_versions","project_workflows","factory_events","factory_pins"):
            for op in ("insert","update","delete"):
                ref = "OLD" if op=="delete" else "NEW"
                task = ref+".task_id"
                pid = ref+".project_id" if table!="factory_pins" else f"(SELECT project_id FROM tasks WHERE id={task})"
                refresh = ""
                if table in ("runs","factory_tasks","factory_pins"):
                    refresh = f"""DELETE FROM factory_index WHERE task_id={task};
                        INSERT INTO factory_index SELECT f.project_id,f.task_id,COALESCE(r.status,f.state),
                        COALESCE(CAST(strftime('%s',r.updated_at) AS REAL),c.started,0),v.stamp
                        FROM factory_tasks f JOIN factory_revisions v ON f.project_id=v.project_id
                        LEFT JOIN factory_checks c ON c.id=f.check_id
                        LEFT JOIN runs r ON r.rowid=(SELECT x.rowid FROM runs x WHERE x.task_id=f.task_id
                            ORDER BY created_at DESC,x.rowid DESC LIMIT 1) WHERE f.task_id={task};"""
                db.execute(f"""CREATE TRIGGER wf_idx_{table}_{op} AFTER {op} ON {table}
                    BEGIN INSERT INTO factory_revisions VALUES({pid},1)
                    ON CONFLICT(project_id) DO UPDATE SET stamp=stamp+1;
                    {refresh} END""")
        db.execute("UPDATE factory_tasks SET state=state")
    db.execute("""INSERT OR IGNORE INTO factory_policies SELECT project_id,revision,?,options FROM factory_settings""",
               (time.time(),))
    db.execute("""INSERT OR IGNORE INTO factory_task_policy SELECT task_id,s.revision FROM factory_tasks f
                  JOIN factory_settings s ON s.project_id=f.project_id""")
    factory_stats.install(db)


def event(db, pid, status, detail, *, check=None, task=None, evidence=None, reason=None, delivery=None, digest=None):
    return db.execute("""INSERT INTO factory_events(project_id,created,delivery,digest,status,detail,check_id,
        task_id,evidence,reason) VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (pid,time.time(),delivery,digest,status,redact(detail)[:16000],check,task,evidence,reason)).lastrowid


def delivery_key(text, key):
    if key is not None and (not isinstance(key,str) or not key.strip() or len(key)>256):
        raise ValueError("Некорректный ID доставки")
    digest = sha256(text.strip().encode()).hexdigest()
    return (sha256(key.encode()).hexdigest() if key else digest), digest


def linked(db, pid, evidence):
    row = db.execute("""SELECT task_id FROM factory_events WHERE project_id=? AND evidence=?
                        AND task_id IS NOT NULL ORDER BY id DESC LIMIT 1""",(pid,evidence)).fetchone()
    if not row:
        row = db.execute("SELECT task_id FROM factory_tasks WHERE project_id=? AND fingerprint IN (?,?)",
                         (pid,"ocr:"+evidence,"notice:"+evidence)).fetchone()
    return row and row[0]


def prior_reason(db, pid, key, rows):
    """Reuse an open case. Late observations pre-dating a fix belong to its history."""
    prior = db.execute("""SELECT f.task_id,i.status,x.created FROM factory_tasks f
        JOIN factory_index i ON i.task_id=f.task_id LEFT JOIN factory_fixes x ON x.task_id=f.task_id
        WHERE f.project_id=? AND (f.fingerprint=? OR substr(f.fingerprint,1,?)=?)
        ORDER BY f.rowid DESC,x.created DESC LIMIT 1""",(pid,key,len(key)+1,key+"#")).fetchone()
    if not prior:
        return None, key, False
    if not rows or prior["status"] not in ("stopped","done","cancelled","failed"):
        return prior[0], key, False
    if rows and prior["created"]:
        versions={r[0] for r in db.execute("""SELECT p.processor FROM factory_processors p
            JOIN factory_events e ON e.project_id=p.project_id AND e.evidence=p.evidence
            WHERE e.task_id=? AND p.processor IS NOT NULL""",(prior[0],))}
        try:
            def stamp(row):
                dt = datetime.fromisoformat(row["finished"])
                return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
            if versions and all(row.get("processor_version") in versions and stamp(row)<=prior["created"] for row in rows):
                return prior[0],key,False
        except (KeyError,ValueError,TypeError):
            pass
    return None, key+"#"+str(time.time_ns()), True


def policy(db,task_id):
    row = db.execute("""SELECT p.revision,p.options,v.version FROM factory_task_policy b
        JOIN factory_tasks f ON f.task_id=b.task_id JOIN factory_policies p ON
        p.project_id=f.project_id AND p.revision=b.revision LEFT JOIN factory_pins v ON v.task_id=f.task_id
        WHERE b.task_id=?""",(task_id,)).fetchone()
    if not row:
        return {}
    options = json.loads(row["options"])
    return dict(revision=row["revision"],version=row["version"],**{k:options[k] for k in (
        "automation","sequence","integrate","wait_hours","trust_checks","auto_slice","release_waiting",
        "ocr_proof","retention_days","recover_reads","isolated_history") if k in options})


def history(db,pid,base):
    return [dict(row) for row in db.execute("""SELECT task_id,sha,summary,created FROM factory_fixes
        WHERE project_id=? AND base=? ORDER BY created DESC LIMIT 15""",(pid,base))]


def save_fix(db,run_id,state):
    task = state["task"]
    delivery = state.get("delivery",{})
    sha = delivery.get("commit")
    if not sha or not state.get("factory"):
        return
    summary = [task["prompt"].splitlines()[0][:140], delivery.get("message","")]
    for item in state["results"]:
        if item["phase"]=="build" and item.get("outcome")!="rejected":
            data = item["result"]
            summary.extend([str(data.get("fix_summary",""))[:350],", ".join(data.get("changed_paths",[]))[:350]])
    db.execute("""INSERT OR IGNORE INTO factory_fixes(project_id,base,task_id,run_id,created,parent,sha,
        tree,summary,integrated) VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (task["project_id"],task["base_branch"],task["id"],run_id,time.time(),task["base_sha"],sha,
         json.dumps(state.get("snapshot")),redact("\n".join(summary))[:1100],bool(delivery.get("merged"))))
