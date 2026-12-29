"""Versioned observation plans. No deployment, diagnosis or routing by inference."""

from contextlib import closing
from datetime import datetime
import json
from threading import Lock
import time
from uuid import uuid4

from . import factory_journal as j, ocr_source

_busy = set()
_lock = Lock()


def apply(db, pid, key, action, body):
    row = db.execute("SELECT * FROM journal_plans WHERE project_id=? AND subject=?", (pid, key)).fetchone()
    if action == "plan":
        plan = {
            k: j.required(body, k)
            for k in ("environment", "criteria", "before", "after", "since", "sufficiency")
        }
        plan["profile"] = j.required(body, "profile", optional=True)
        plan["source"] = j.choose(body, "source", ("manual", "ocr"))
        plan["scheduled"] = body.get("scheduled") is True
        if plan["scheduled"] and plan["source"] != "ocr":
            raise ValueError("Расписание доступно только для источника OCR")
        plan["population"] = (
            j.choose(body, "population", ("cohort", "signals", "sample"))
            if "population" in body
            else "signals"
        )
        plan["interval"] = int(body.get("interval") or 60)
        if plan["source"] == "ocr" and not plan["profile"]:
            raise ValueError("Укажите профиль OCR")
        datetime.fromisoformat(plan["since"])
        if plan["before"] == plan["after"] or not 1 <= plan["interval"] <= 43200:
            raise ValueError("Нужны разные версии и интервал от 1 до 43200 минут")
        version = row["version"] + 1 if row else 1
        if body.get("portable") is True:
            j.save_template(db, pid, plan)
        db.execute(
            """INSERT OR REPLACE INTO journal_plans(project_id,subject,version,plan,next_at)
                   VALUES (?,?,?,?,?)""",
            (pid, key, version, j.dump(plan), time.time() if plan["scheduled"] else None),
        )
        return dict(plan, version=version)
    if not row or body.get("version") != row["version"]:
        raise ValueError("Проверьте версию плана")
    version = row["version"]
    plan = json.loads(row["plan"])
    samples = body.get("samples")
    if not isinstance(samples, list) or not samples:
        raise ValueError("Требуется список наблюдений")
    written = []
    for item in samples:
        if not isinstance(item, dict):
            raise ValueError("Проверьте данные наблюдения")
        record = {
            k: j.required(item, k, optional=k in ("document", "revision", "instance"))
            for k in ("id", "document", "revision", "instance", "at", "evidence")
        }
        datetime.fromisoformat(record["at"])
        record["outcome"] = j.choose(
            item, "outcome", ("confirmed", "clear", "unknown", "excluded", "candidate")
        )
        record["group"] = next(
            (g for g in ("before", "after") if plan[g] == record["revision"]), "unassigned"
        )
        if upsert(db, pid, key, version, record):
            written.append(record)
    return dict(version=version, samples=written)


def upsert(db, pid, key, version, record, *, new_only=False):
    key_params = (pid, key, version, record["id"])
    current = db.execute(
        """SELECT data FROM journal_samples WHERE project_id=? AND subject=? AND version=?
                       AND sample=?""",
        key_params,
    ).fetchone()
    if current and (new_only or json.loads(current[0]) == record):
        return False
    db.execute(
        "INSERT OR REPLACE INTO journal_samples VALUES (?,?,?,?,?,?)", (*key_params, j.now(), j.dump(record))
    )
    return True


def report(db, pid, key, query):
    row = db.execute("SELECT * FROM journal_plans WHERE project_id=? AND subject=?", (pid, key)).fetchone()
    if not row:
        return None
    version = int(query.get("plan") or row["version"])
    past = list(j.changes(db, pid, key, actions=["plan"]))
    plan = next((e["data"] for e in past if e["data"]["version"] == version), None)
    if not plan:
        raise ValueError("План не найден")
    groups = {}
    data = []
    for r in db.execute(
        """SELECT data FROM journal_samples WHERE project_id=? AND subject=? AND version=?
                            ORDER BY updated DESC,sample""",
        (pid, key, version),
    ):
        data.append(json.loads(r[0]))
    for g in ("before", "after", "unassigned"):
        members = [s for s in data if s["group"] == g]
        eligible = [s for s in members if s["outcome"] != "excluded"]
        known = [s for s in eligible if s["outcome"] in ("confirmed", "clear")]
        count = sum(s["outcome"] == "confirmed" for s in known)
        groups[g] = dict(
            total=len(members),
            eligible=len(eligible),
            known=len(known),
            confirmed=count,
            documents=len({s["document"] for s in members if s.get("document")}),
            unknown=len(eligible) - len(known),
            excluded=len(members) - len(eligible),
            rate=count / len(known)
            if known and g != "unassigned" and plan.get("population") != "signals"
            else None,
            coverage=len(known) / len(eligible) if eligible else None,
        )
    a, b = groups["before"]["rate"], groups["after"]["rate"]
    diff = None if a is None or b is None else b - a
    if query.get("group"):
        data = [s for s in data if s["group"] == query["group"]]
    return dict(
        plan=plan,
        current=row["version"],
        groups=groups,
        delta=diff,
        reduction=-diff / a if diff is not None and a else None,
        updated=row["updated"],
        error=row["error"],
        next_at=row["next_at"],
        samples=j.page(data, {"offset": query.get("samples_offset")}),
    )


def scan(store, pid, key, *, background=False):
    with _lock:
        if (pid, key) in _busy:
            raise ValueError("Проверка уже выполняется")
        _busy.add((pid, key))
    try:
        return _scan(store, pid, key, background)
    finally:
        with _lock:
            _busy.discard((pid, key))


def _scan(store, pid, key, background):
    with closing(store.connect()) as db:
        row = db.execute(
            """SELECT p.*,s.options,c.paused,c.started_at FROM journal_plans p
            JOIN factory_settings s USING(project_id) JOIN factory_controls c USING(project_id)
            WHERE p.project_id=? AND p.subject=?""",
            (pid, key),
        ).fetchone()
        if not row or key not in j.tasks(db, pid):
            raise ValueError("Нет активного плана наблюдения")
        plan = json.loads(row["plan"])
        opts = json.loads(row["options"])
        if plan["source"] != "ocr" or opts["source"] != "ocr" or not opts["phase_enabled"]:
            raise ValueError("Проверьте источник OCR в Intake и плане")
        if background and (
            not opts.get("watch_fixes")
            or row["paused"]
            or not row["started_at"]
            or not plan["scheduled"]
            or not row["next_at"]
            or row["next_at"] > time.time()
        ):
            return
        version = row["version"]
        cursor = json.loads(row["cursor"] or "null")
    data = []
    error = None
    try:
        data = ocr_source._read(
            store, pid, dict(journal=True, profile=plan["profile"], since=plan["since"], cursor=cursor)
        )
        if not isinstance(data, list) or any(
            not isinstance(s, dict) or not s.get("id") or not s.get("at") for s in data
        ):
            raise ValueError("Некорректный ответ OCR")
    except (ValueError, OSError) as exc:
        error = j.clean(exc)
        data = []
    with store.transaction() as db:
        current = db.execute(
            "SELECT version FROM journal_plans WHERE project_id=? AND subject=?", (pid, key)
        ).fetchone()
        if not current or current[0] != version:
            raise ValueError("План изменён во время чтения")
        added = []
        for s in data:
            # processor_version is a hint, not proof of the deployed fix or of the outcome.
            record = dict(
                id=str(s["id"]),
                at=s["at"],
                document=str(s.get("document") or ""),
                processor=s.get("processor"),
                revision="",
                group="unassigned",
                outcome="unknown",
                evidence="OCR · " + str(s["id"]),
            )
            if upsert(db, pid, key, version, record, new_only=True):
                added.append(record)
        if data:
            cursor = [data[-1]["at"], data[-1]["id"]]
        next_at = (
            time.time() + (5 if len(data) == 200 else plan["interval"] * 60) if plan["scheduled"] else None
        )
        db.execute(
            """UPDATE journal_plans SET cursor=?,updated=CASE WHEN ? IS NULL THEN ? ELSE updated END,
                      next_at=?,error=? WHERE project_id=? AND subject=?""",
            (j.dump(cursor), error, j.now(), next_at, error, pid, key),
        )
        result = dict(version=version, received=len(data), added=len(added), error=error)
        j.append(db, pid, key, "scan", dict(result, samples=added), uuid4().hex, "intake")
    return result


def due(store):
    with closing(store.connect()) as db:
        return list(
            db.execute(
                """SELECT p.project_id,p.subject FROM journal_plans p
            JOIN factory_settings s USING(project_id) JOIN factory_controls c USING(project_id)
            WHERE p.next_at<=? AND c.paused=0 AND c.started_at IS NOT NULL AND
            json_extract(s.options,'$.watch_fixes')=1 AND json_extract(s.options,'$.phase_enabled')=1
            AND json_extract(s.options,'$.source')='ocr' AND json_extract(p.plan,'$.source')='ocr'""",
                (time.time(),),
            )
        )
