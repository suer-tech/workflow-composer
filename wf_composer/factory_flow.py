"""Transactional intake controls and immutable maps for project factories."""
from datetime import timedelta
from math import ceil
from statistics import median
import json
import time

from .config import factory_preset, normalise_config
from .settings import SettingsService, effective_prompts

TABLES = (
    """CREATE TABLE IF NOT EXISTS factory_controls(
        project_id TEXT PRIMARY KEY REFERENCES projects(id), paused INTEGER DEFAULT 0,
        queue_paused INTEGER DEFAULT 0, accepted INTEGER DEFAULT 0, started_at REAL)""",
    """CREATE TABLE IF NOT EXISTS factory_versions(
        project_id TEXT REFERENCES projects(id), version INTEGER, created REAL,
        config TEXT, prompts TEXT, PRIMARY KEY(project_id,version))""",
    """CREATE TABLE IF NOT EXISTS factory_pins(
        task_id TEXT PRIMARY KEY REFERENCES tasks(id), version INTEGER)""",
    "CREATE INDEX IF NOT EXISTS factory_checks_project ON factory_checks(project_id,id)",
    "CREATE INDEX IF NOT EXISTS factory_runs_task ON runs(task_id,created_at)",
)

def controls(db, pid):
    row = db.execute("SELECT paused,queue_paused,accepted,started_at FROM factory_controls WHERE project_id=?", (pid,)).fetchone()
    return dict(row) if row else dict(paused=0, queue_paused=0, accepted=0, started_at=None)


def record_version(db, pid):
    # SettingsService is also used without a factory (standalone engine).
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='factory_versions'").fetchone():
        return
    if not db.execute("SELECT 1 FROM factory_settings WHERE project_id=?", (pid,)).fetchone():
        return
    row = db.execute("SELECT config_json FROM project_workflows WHERE project_id=?", (pid,)).fetchone()
    config = normalise_config(json.loads(row[0])) if row else factory_preset("fast")
    prompts = effective_prompts(SettingsService.read_prompts(db, pid))
    last = db.execute("SELECT * FROM factory_versions WHERE project_id=? ORDER BY version DESC LIMIT 1", (pid,)).fetchone()
    # Newly introduced, disabled options are defaults, not user edits to the factory.
    if last and normalise_config(json.loads(last["config"])) == config and json.loads(last["prompts"]) == prompts:
        return last["version"]
    version = last["version"] + 1 if last else 1
    db.execute("INSERT INTO factory_versions VALUES(?,?,?,?,?)",
               (pid, version, time.time(), json.dumps(config,ensure_ascii=False), json.dumps(prompts,ensure_ascii=False)))
    return version


def restore(db, pid, row):
    config = json.loads(row["config"])
    SettingsService.write_project_workflow(db, pid, config)
    defaults = effective_prompts({})
    target = {}
    for phase, roles in json.loads(row["prompts"]).items():
        target[phase] = {role:r["text"] for role,r in roles.items()
                         if r["version"] or defaults[phase].get(role,{}).get("text") != r["text"]}
        # An overridden common reviewer suppresses the catalog's specialist roles.
        if "reviewer" in target[phase]:
            target[phase].update({k:r["text"] for k,r in roles.items() if k.startswith("reviewer:")})
    replace_prompts(db,pid,target)
    return record_version(db, pid)


def replace_prompts(db,pid,prompts,merge=False):
    if not merge:
        for phase,roles in SettingsService.read_prompts(db,pid).items():
            for role,record in roles.items():
                if role not in prompts.get(phase,{}):
                    db.execute("INSERT INTO prompt_versions(project_id,phase,role,version,text) VALUES(?,?,?,?,?)",
                               (pid,phase,role,record["version"]+1,""))
    for phase,roles in prompts.items():
        for role,text in roles.items():
            SettingsService.write_prompt(db,pid,phase,role,text)


def validate_map(opts,config):
    if not opts.get("phase_enabled",True):
        return
    if opts.get("source")=="ocr" and opts.get("notifications"):
        enrich = config["phases"]["enrich"]
        if not enrich["enabled"] or not enrich["settings"].get("ocr_agent"):
            raise ValueError("Включите этап «Диагностика» в Enrich на карте проекта")
    if opts.get("sequence") and config["phases"]["build"]["enabled"] and not config["completion"]["auto_commit"]:
        raise ValueError("Включите локальный коммит для передачи правок следующей задаче")
    if opts.get("ocr_proof") and config["phases"]["build"]["enabled"]:
        review = config["phases"]["review"]
        cfg = review["settings"]
        if not config["phases"]["verify"]["enabled"] or not review["enabled"] or not (
            {"test","lint"} <= set(config["phases"]["verify"]["settings"]["checks"]) and
            {"security","correctness","test_completeness"} <= set(cfg["roles"])
            and cfg["adversarial"] and cfg["clean_runs_required"]>=2 and not cfg.get("adaptive_rounds")):
            raise ValueError("Профиль OCR требует Verify, Security, Correctness и Test Completeness с Арбитром в двух полных раундах Review")
    if opts.get("integrate") and not all(config["phases"][k]["enabled"] for k in ("build","verify","review","approve")):
        raise ValueError("Для автоматической интеграции включите Build, Verify, Review и Approve")
    if opts.get("integrate") and not config["completion"]["auto_commit"]:
        raise ValueError("Для интеграции включите локальный коммит")


def pin(db, pid, task_id):
    db.execute("""INSERT OR IGNORE INTO factory_task_policy SELECT ?,revision FROM factory_settings
                  WHERE project_id=?""",(task_id,pid))
    version = db.execute("SELECT MAX(version) FROM factory_versions WHERE project_id=?", (pid,)).fetchone()[0]
    db.execute("INSERT OR REPLACE INTO factory_pins VALUES(?,?)", (task_id, version))


def pinned_prompts(db, task_id):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='factory_pins'").fetchone():
        return
    row = db.execute("""SELECT v.prompts FROM factory_pins p JOIN tasks t ON p.task_id=t.id
        JOIN factory_versions v ON v.project_id=t.project_id AND v.version=p.version
        WHERE p.task_id=?""", (task_id,)).fetchone()
    return json.loads(row[0]) if row else None


PENDING = """FROM factory_tasks f WHERE f.project_id=? AND f.state IN ('queued','created')
             AND NOT EXISTS (SELECT 1 FROM runs WHERE task_id=f.task_id)"""


def free_slots(db, pid, opts):
    can_release = opts.get("release_waiting") and not opts.get("sequence")
    rows = db.execute("""SELECT status,workspace,json_extract(state_json,'$.project_root') root,
        json_extract(state_json,'$.factory.release_waiting') release_slot,
        json_extract(state_json,'$.factory.sequence') sequential
        FROM runs WHERE project_id=? AND status IN ('running','waiting')""",(pid,)).fetchall()
    active = len(rows)
    if any(r["sequential"] for r in rows):
        return 0
    if can_release:
        waiting = [r for r in rows if r["status"]=="waiting"]
        if len(waiting)>=opts.get("wait_limit",10):
            return 0
        active -= sum(1 for r in waiting if r["release_slot"] and r["root"] and r["workspace"]!=r["root"])
    if opts.get("sequence"):
        return 1-active
    return opts.get("parallel", 1) - active


def intake_limit(opts):
    if opts["intake"] == "single":
        return 1
    return opts["batch_size"] if opts["intake"] == "batch" else None


def filled(opts, ctl):
    limit = intake_limit(opts)
    return limit is not None and ctl["accepted"] >= limit


def capacity(db, pid, opts, ctl):
    if not opts["phase_enabled"] or ctl["paused"] or ctl["started_at"] is None:
        return 0
    free = opts["queue_limit"] - db.execute("SELECT COUNT(*) "+PENDING, (pid,)).fetchone()[0]
    limit = intake_limit(opts)
    if limit is not None:
        free = min(free, limit-ctl["accepted"])
    return max(0, free)


def reserve(db, pid, opts, count, *, in_flight=False):
    if not count:
        return
    ctl = controls(db, pid)
    if in_flight:
        # Pausing new arrivals does not discard an already admitted check.
        ctl["paused"] = False
    if count > capacity(db, pid, opts, ctl):
        raise ValueError("Недостаточно места в очереди или пакете. Приём не выполнен.")
    total = ctl["accepted"] + count
    db.execute("UPDATE factory_controls SET accepted=? WHERE project_id=?", (total, pid))
    if filled(opts, {"accepted": total}):
        db.execute("UPDATE factory_settings SET next_at=NULL WHERE project_id=?", (pid,))


def intake_status(db, pid, opts):
    ctl = controls(db, pid)
    recent = db.execute("""SELECT status,detail,started FROM factory_checks WHERE project_id=?
        ORDER BY id DESC LIMIT 1""", (pid,)).fetchone()
    active = {row[0] for row in db.execute(
        "SELECT DISTINCT status FROM factory_checks WHERE project_id=? AND status IN ('running','inbox')", (pid,))}
    active_steps = [key for status, key in (("inbox", "notifications"), ("running", "schedule")) if status in active]
    if not opts["phase_enabled"]:
        state = "off"
    elif active_steps:
        state = "working"
    elif ctl["started_at"] is None:
        state = "idle"
    elif filled(opts, ctl):
        state = "closed" if opts["intake"] == "single" else "filled"
    elif ctl["paused"]:
        state = "paused"
    elif recent and recent["started"] >= ctl["started_at"] and recent["status"] in ("error","interrupted"):
        state = "error"
    elif not capacity(db, pid, opts, ctl):
        state = "full"
    else:
        state = "open"
    receiving = bool(opts["phase_enabled"] and ctl["started_at"] is not None and
                     not ctl["paused"] and not filled(opts, ctl))
    return dict(**ctl, receiving=receiving, status=state, active_steps=active_steps, error=recent["detail"] if state=="error" else None)


def board_stamp(db, pid):
    """Cheap poll: no run JSON, model data or check output until something changes."""
    row = db.execute("SELECT stamp FROM factory_revisions WHERE project_id=?",(pid,)).fetchone()
    return str(row[0] if row else 0)


TERMINAL = "('done','cancelled','stopped')"


def _task_result(db, rid, sha, outcome, route):
    """Count applied judge corrections once per attempt, not findings or Review routes."""
    rejected = set()
    pending = None
    revisions = 0
    for kind, attempt, reviewer, actor in db.execute("""
        SELECT kind, json_extract(payload,'$.attempt_id'), json_extract(payload,'$.reviewer'),
               json_extract(payload,'$.decided_by')
        FROM events WHERE run_id=? AND kind IN
        ('phase_rejected','phase_completed','transition','ocr_revision','route_research') ORDER BY id""", (rid,)):
        if (kind == "ocr_revision" and reviewer == "judge") or (kind == "route_research" and actor == "agent"):
            revisions += 1
        elif kind in ("phase_completed", "phase_rejected"):
            pending = attempt if kind == "phase_rejected" else None
        elif kind == "transition":
            if pending:
                rejected.add(pending)
            pending = None
    # Only open version records for a rejected phase or an uncommitted Build.
    changed = bool(sha)
    if rejected or (not changed and outcome in ("develop", None)):
        for attempt, phase, status, files, judge in db.execute("""
            SELECT json_extract(v.value,'$.attempt_id'), json_extract(v.value,'$.phase'),
                   json_extract(v.value,'$.outcome'), json_array_length(v.value,'$.result.changed_paths'),
                   EXISTS(SELECT 1 FROM json_each(v.value,'$.reviews') r
                          WHERE json_extract(r.value,'$.reviewer')='judge'
                            AND json_extract(r.value,'$.verdict')='reject'
                            AND coalesce(json_extract(r.value,'$.stage'),'gate')='gate')
            FROM runs, json_each(state_json,'$.results') v WHERE run_id=?""", (rid,)):
            if judge and attempt in rejected:
                revisions += 1
                rejected.remove(attempt)
            if phase == "build" and status == "accepted" and files:
                changed = True
    if changed:
        return "changed", revisions
    if outcome == "close_case" and route == "already_fixed":
        return "already_fixed", revisions
    return outcome or "unknown", revisions


def board_outcomes(db, pid, today, previous=None, results=None):
    """One current outcome per factory task, by local day, independent of archive pagination."""
    days = {(today - timedelta(days=i)).date().isoformat():
            dict(done=0, stopped=0, cancelled=0, committed=0, integrated=0, durations=[], decisions={}, judge_returns=[])
            for i in range(6, -1, -1)}
    # Resolve the same latest run as board_tasks. A retry supersedes the
    # earlier result; ordinary tasks in the project never enter this index.
    for day, status, seconds, sha, integrated, rid, revision, outcome, route in db.execute(f"""
        SELECT date(i.changed,'unixepoch','localtime'),i.status,
               (julianday(r.updated_at)-julianday(r.created_at))*86400, x.sha,x.integrated,r.run_id,r.revision,o.outcome,o.route
        FROM factory_index i
        LEFT JOIN runs r ON r.rowid=(SELECT rowid FROM runs WHERE task_id=i.task_id
                                     ORDER BY created_at DESC,rowid DESC LIMIT 1)
        LEFT JOIN factory_fixes x ON x.run_id=r.run_id
        LEFT JOIN factory_observations o ON o.run_id=r.run_id AND o.project_id=i.project_id
        WHERE i.project_id=? AND i.status IN {TERMINAL} AND i.changed>=?""",
        (pid, (today - timedelta(days=6)).timestamp())):
        if day not in days:
            continue
        row = days[day]
        row[status] += 1
        if status == "done":
            key = (rid, revision, sha, outcome, route)
            if previous and key in previous:
                result, count = previous[key]
            else:
                result, count = _task_result(db, rid, sha, outcome, route) if rid else ("unknown", None)
            if results is not None and rid:
                results[key] = (result, count)
            row["decisions"][result] = row["decisions"].get(result, 0) + 1
            if count is not None:
                row["judge_returns"].append(count)
            if seconds is not None and seconds >= 0:
                row["durations"].append(round(seconds, 3))
            if sha:
                row["committed"] += 1
                row["integrated"] += int(bool(integrated))
    result = []
    for day, row in days.items():
        durations = sorted(row.pop("durations"))
        n = len(durations)
        result.append(dict(date=day, **row, timed=n, median=median(durations) if n else None,
                           p90=durations[ceil(.9*n)-1] if n else None))
    return result


def board_tasks(db, pid, offset=0, archive=False, after=0):
    if archive:
        selection = f"SELECT task_id FROM factory_index WHERE project_id=?1 AND status IN {TERMINAL} ORDER BY changed DESC,rowid DESC LIMIT 50 OFFSET ?2"
    else:
        selection = f"""SELECT task_id FROM factory_index WHERE project_id=?1 AND status NOT IN {TERMINAL} AND stamp>?2
            UNION ALL SELECT task_id FROM (SELECT task_id,stamp FROM factory_index
            WHERE project_id=?1 AND status IN {TERMINAL} ORDER BY changed DESC,rowid DESC LIMIT 50) WHERE stamp>?2"""
    # Read only the current step, no prompt histories, logs or document payloads.
    rows = db.execute(f"""SELECT t.id,t.number,substr(t.prompt,1,160) title,f.check_id,
        c.started,CASE WHEN f.state='failed' THEN (SELECT detail FROM factory_events WHERE task_id=f.task_id
            AND status='failed' ORDER BY id DESC LIMIT 1) END error,
        (SELECT revision FROM factory_task_policy WHERE task_id=f.task_id) policy,
        (SELECT sha FROM factory_fixes WHERE run_id=r.run_id) commit_sha,
        (SELECT integrated FROM factory_fixes WHERE run_id=r.run_id) integrated,
        CASE WHEN r.status='waiting' THEN json_extract(r.state_json,'$.decision.decision_id') END decision_id,
        CASE WHEN r.status='waiting' THEN substr(json_extract(r.state_json,'$.decision.prompt'),1,240) END question,
        c.model='Уведомление' notice,p.version,r.run_id,r.phase,r.updated_at,
        COALESCE(r.status,f.state) status,r.story_id,
        CASE WHEN f.fingerprint LIKE 'followup:%' THEN (SELECT reason FROM factory_events
            WHERE task_id=f.task_id AND status='follow_up' ORDER BY id LIMIT 1) END parent_task_id,
        json_extract(r.state_json,'$.routing.follow_ups') follow_ups,
        CASE WHEN r.status IN ('running','waiting') THEN json_extract(r.state_json,'$.queue[0].active_stage') END stage,
        CASE WHEN r.status IN ('running','waiting') THEN json_extract(r.state_json,'$.queue[0].active_reviewer') END reviewer,
        CASE WHEN r.status IN ('running','waiting') THEN json_extract(r.state_json,'$.queue[0].active_check') END check_name,
        CASE WHEN r.status IN ('running','waiting') THEN json_extract(r.state_json,'$.decision.kind') END decision,
        CASE WHEN r.status IN ('running','waiting') THEN json_extract(r.state_json,'$.hierarchical') END hierarchical,
        CASE WHEN r.story_id IS NOT NULL AND r.status IN ('running','waiting') THEN json_extract(r.state_json,'$.epics') END epics
        FROM factory_tasks f JOIN tasks t ON t.id=f.task_id JOIN factory_checks c ON c.id=f.check_id
        LEFT JOIN factory_pins p ON p.task_id=f.task_id
        LEFT JOIN runs r ON r.rowid=(SELECT x.rowid FROM runs x WHERE x.task_id=f.task_id
            ORDER BY x.created_at DESC,x.rowid DESC LIMIT 1)
        WHERE f.task_id IN ({selection}) ORDER BY t.number""", (pid,offset if archive else after))
    for row in rows:
        item = dict(row)
        item["follow_ups"] = json.loads(item["follow_ups"] or "[]")
        epics = json.loads(item.pop("epics") or "[]")
        if not item.pop("hierarchical"):
            item["story_id"] = None
        item["epic_id"] = next((e["id"] for e in epics if item["story_id"] in e["story_ids"]), None)
        yield item
