"""Project incident register. Immutable sources plus a versioned operator ledger."""

from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from uuid import uuid4

from .engine_storage import dump, now
from .redaction import mask, sensitive

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS journal_changes(
        id INTEGER PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), subject TEXT NOT NULL,
        action TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL, data TEXT NOT NULL,
        request_id TEXT NOT NULL, UNIQUE(project_id,request_id))""",
    "CREATE INDEX IF NOT EXISTS journal_subject ON journal_changes(project_id,subject,id)",
    """CREATE TABLE IF NOT EXISTS journal_links(
        project_id TEXT NOT NULL, task_id TEXT NOT NULL REFERENCES tasks(id), subject TEXT NOT NULL,
        PRIMARY KEY(project_id,task_id,subject))""",
    """CREATE TABLE IF NOT EXISTS journal_plans(
        project_id TEXT NOT NULL, subject TEXT NOT NULL, version INTEGER NOT NULL,
        plan TEXT NOT NULL, next_at REAL, cursor TEXT, updated TEXT, error TEXT,
        PRIMARY KEY(project_id,subject))""",
    """CREATE TABLE IF NOT EXISTS journal_samples(
        project_id TEXT NOT NULL, subject TEXT NOT NULL, version INTEGER NOT NULL, sample TEXT NOT NULL,
        updated TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(project_id,subject,version,sample))""",
    """CREATE TABLE IF NOT EXISTS journal_manifests(
        run_id TEXT PRIMARY KEY REFERENCES runs(run_id) ON DELETE CASCADE, data TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS journal_templates(
        project_id TEXT NOT NULL REFERENCES projects(id), key TEXT NOT NULL, data TEXT NOT NULL,
        PRIMARY KEY(project_id,key))""",
    """CREATE INDEX IF NOT EXISTS journal_events ON events(run_id,kind,id)""",
)


def install(db):
    for sql in SCHEMA:
        db.execute(sql)


def save_template(db, pid, data):
    template = {k: required(data, k, optional=k == "profile") for k in ("criteria", "sufficiency", "profile")}
    template["source"] = choose(data, "source", ("manual", "ocr"))
    template["population"] = choose(data, "population", ("signals", "sample", "cohort"))
    db.execute(
        "INSERT OR IGNORE INTO journal_templates VALUES(?,?,?)", (pid, fingerprint(template), dump(template))
    )


def templates(db, pid):
    return [
        json.loads(row[0])
        for row in db.execute("SELECT data FROM journal_templates WHERE project_id=? ORDER BY key", (pid,))
    ]


def fingerprint(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def manifest(state, config):
    from pathlib import Path
    from importlib.metadata import version, PackageNotFoundError

    try:
        release = version("wf-composer")
    except PackageNotFoundError:
        release = None
    root = Path(__file__).parent
    files = sorted([*root.glob("*.py"), *root.glob("pi/*.mjs")])
    code = sha256()
    for path in files:
        code.update(path.name.encode())
        code.update(path.read_bytes())
    policy = state.get("factory", {})
    return dict(
        schema=1,
        composer=release,
        build=code.hexdigest(),
        config=fingerprint(config),
        incidents=state.get("incident_refs", []),
        policy=policy,
        prompts=fingerprint(state.get("prompts")),
        knowledge=fingerprint(state["knowledge"]) if state.get("knowledge") else None,
        phases=state.get("phases"),
        memory=not policy.get("isolated_history", False),
    )


def clean(value):
    return mask(str(value or ""), binary=True)


def required(data, key, *, optional=False):
    value = data.get(key, "")
    if not isinstance(value, str) or (not optional and not value.strip()) or sensitive(value):
        raise ValueError("Нужно значение без секретов · " + key)
    return clean(value.strip())


def revision(db, pid):
    return db.execute(
        "SELECT coalesce(max(id),0) FROM journal_changes WHERE project_id=?", (pid,)
    ).fetchone()[0]


def append(db, pid, subject, action, data, request_id, actor="operator"):
    return db.execute(
        """INSERT INTO journal_changes(project_id,subject,action,actor,at,data,request_id)
                       VALUES(?,?,?,?,?,?,?)""",
        (pid, subject, action, actor, now(), dump(data), request_id),
    ).lastrowid


# Group exact source identifiers only. No title, symptom or field matching.
# A replay can share the processing key. A follow-up is its own investigation.
SOURCE = """
WITH source AS (
  SELECT f.task_id,t.number,f.fingerprint,f.state,c.started,
    substr(t.prompt,1,min(instr(t.prompt||char(10),char(10))-1,150)) AS heading,
    CASE WHEN f.fingerprint LIKE 'followup:%' THEN 'followup'
         WHEN f.fingerprint LIKE 'replay:%' THEN 'replay' ELSE 'intake' END AS source,
    CASE WHEN f.fingerprint NOT LIKE 'followup:%' THEN
      (SELECT e.evidence FROM factory_events e WHERE e.project_id=?1 AND e.task_id=f.task_id
       AND e.evidence IS NOT NULL AND e.evidence!='' ORDER BY e.id LIMIT 1) END AS evidence
  FROM factory_tasks f JOIN tasks t ON t.id=f.task_id AND t.project_id=f.project_id
  JOIN factory_checks c ON c.id=f.check_id WHERE f.project_id=?1
), base AS (
  SELECT *, 'I-'||min(number) OVER(PARTITION BY coalesce('source:'||evidence,'task:'||task_id)) original
  FROM source
), linked AS (
  SELECT b.*,coalesce(l.subject,b.original) AS incident FROM base b
  LEFT JOIN journal_links l ON l.project_id=?1 AND l.task_id=b.task_id
), items AS (
  SELECT l.*,r.run_id,r.created_at,r.updated_at,r.status,r.phase,r.base_sha,
    coalesce(o.version,p.version) version,o.profile,o.field,o.revision AS affected,o.diagnosis,
    o.route,o.review,o.outcome,x.sha,x.integrated,x.cleaned
  FROM linked l LEFT JOIN runs r ON r.task_id=l.task_id AND r.project_id=?1
  LEFT JOIN factory_observations o ON o.run_id=r.run_id AND o.project_id=?1
  LEFT JOIN factory_pins p ON p.task_id=l.task_id
  LEFT JOIN factory_fixes x ON x.run_id=r.run_id AND x.project_id=?1
)
"""


def tasks(db, pid):
    by_id = {}
    for row in db.execute(SOURCE + " SELECT * FROM items ORDER BY number,created_at", (pid,)):
        item = dict(row)
        item["heading"] = clean(item["heading"])
        item["replay"] = item.pop("fingerprint").startswith("replay:")
        item["status"] = item["status"] or item["state"]
        item["created_at"] = (
            item["created_at"] or datetime.fromtimestamp(item["started"], timezone.utc).isoformat()
        )
        by_id.setdefault(item["incident"], []).append(item)
    return by_id


def changes(db, pid, subject=None, *, actions=None):
    sql = "SELECT id,subject,action,actor,at,data FROM journal_changes WHERE project_id=?"
    params = [pid]
    if actions:
        sql += " AND action IN (SELECT value FROM json_each(?))"
        params.append(dump(actions))
    if subject:
        sql += " AND subject=?"
        params.append(subject)
    for row in db.execute(sql + " ORDER BY id", params):
        yield dict(row, data=json.loads(row["data"]))


def page(rows, query, size=30):
    offset = max(0, int(query.get("offset") or 0))
    return dict(
        rows=rows[offset : offset + size],
        total=len(rows),
        offset=offset,
        next_offset=offset + size if len(rows) > offset + size else None,
    )


def title(item):
    return (
        item.get("heading")
        or " · ".join(filter(None, (item["profile"], item["field"])))
        or "Задача №" + str(item["number"])
    )


def receipts(db, pid):
    return [
        dict(row)
        for row in db.execute(
            """SELECT id,task_id,status,delivery,evidence,created,check_id,digest
          FROM factory_events WHERE project_id=? AND task_id IS NOT NULL ORDER BY id""",
            (pid,),
        )
    ]


def incident_rows(db, pid, items):
    updates = defaultdict(list)
    for change in changes(db, pid, actions=["assessment", "deployment"]):
        updates[change["subject"]].append(change)
    ledger = defaultdict(list)
    for entry in receipts(db, pid):
        ledger[entry["task_id"]].append(entry)
    for key, group in items.items():
        latest = max(group, key=lambda i: i["created_at"])
        ids = {row["task_id"] for row in group}
        received = sorted((r for tid in ids for r in ledger[tid]), key=lambda r: r["id"])
        events = updates[key]
        edit = next((x["data"] for x in reversed(events) if x["action"] == "assessment"), {})
        production = [
            x["data"]
            for x in events
            if x["action"] == "deployment" and x["data"]["environment"] == "production"
        ]
        deployment = max(
            production[::-1], key=lambda d: datetime.fromisoformat(d["measured_at"]).timestamp(), default={}
        )
        fix = next((i for i in sorted(group, key=lambda i: i["created_at"], reverse=True) if i["sha"]), {})
        if fix and (
            fix["run_id"] not in deployment.get("runs", [])
            or (deployment.get("commit") and deployment["commit"] != fix["sha"])
        ):
            deployment = {}
        signals = {
            r["digest"] or r["delivery"] or r["id"]
            for r in received
            if r["status"] in ("accepted", "supplement", "finding")
            and not any(i["task_id"] == r["task_id"] and i["replay"] for i in group)
        }
        yield dict(
            id=key,
            title=edit.get("title") or title(latest),
            field=latest["field"],
            profile=latest["profile"],
            analysis=edit.get("analysis") or latest["outcome"] or latest["diagnosis"] or "new",
            observation=edit.get("observation", "unassigned"),
            cause=edit.get("cause"),
            delivery=deployment.get("status", "unknown"),
            code="integrated" if fix.get("integrated") else "committed" if fix else "unknown",
            deployment=deployment,
            release=deployment.get("revision"),
            commit=fix.get("sha"),
            signals=len(signals),
            processings=len({r["evidence"] for r in received if r["evidence"]}),
            tasks=sorted({i["number"] for i in group}),
            runs=sum(bool(i["run_id"]) for i in group),
            updated=max([i["updated_at"] or i["created_at"] for i in group] + [e["at"] for e in events]),
            latest=latest,
            receipts=received,
        )


def search(db, pid, items, query):
    needle = str(query.get("q", "")).casefold().strip()
    found = []
    matches = set()
    if needle:
        db.create_function("fold", 1, lambda text: (text or "").casefold())
        matches = {
            r[0]
            for r in db.execute(
                """SELECT id FROM tasks WHERE project_id=? AND instr(fold(prompt),?)>0""", (pid, needle)
            )
        }
    for row in incident_rows(db, pid, items):
        group = items[row["id"]]
        if query.get("task") and not any(i["task_id"] == query["task"] for i in group):
            continue
        if any(
            query.get(k) and row[k] != query[k]
            for k in ("delivery", "observation", "analysis", "field", "profile")
        ):
            continue
        if query.get("repeat") and (row["runs"] > 1) != (query["repeat"] == "yes"):
            continue
        if not any(
            all(not query.get(k) or str(i[k]) == query[k] for k in ("version", "route", "source"))
            and (not query.get("since") or i["created_at"][:10] >= query["since"])
            and (not query.get("until") or i["created_at"][:10] <= query["until"])
            for i in group
        ):
            continue
        if (
            needle
            and not any(i["task_id"] in matches for i in group)
            and needle not in dump([row, group]).casefold()
        ):
            continue
        row.pop("receipts")
        found.append(row)
    return sorted(found, key=lambda r: r["updated"], reverse=True)


def get(store, pid, query):
    from . import journal_quality, journal_observation

    with closing(store.connect()) as db:
        db.execute("BEGIN")
        items = tasks(db, pid)
        result = dict(revision=revision(db, pid))
        section = query.get("view", "incidents")
        if section == "quality":
            return dict(result, **journal_quality.overview(db, pid, items, query))
        if section == "baseline":
            return dict(
                result,
                tasks=len({i["task_id"] for g in items.values() for i in g}),
                runs=len({i["run_id"] for g in items.values() for i in g if i["run_id"]}),
                incidents=len(items),
                missing_sources=sum(not g[0]["evidence"] for g in items.values()),
            )
        key = query.get("id")
        if not key:
            return dict(result, **page(search(db, pid, items, query), query))
        history = []
        for event in changes(db, pid, key):
            batch = event["data"].pop("samples", None)
            if batch is not None:
                event["data"]["sample_count"] = len(batch)
                if str(event["id"]) == query.get("batch"):
                    event["data"]["records"] = page(batch, {"offset": query.get("batch_offset")})
            history.append(event)
        if key not in items:
            if history:
                return dict(result, archived=True, history=history)
            raise KeyError(key)
        group = items[key]
        item = next(incident_rows(db, pid, {key: group}))
        run = query.get("run") or item["latest"]["run_id"]
        if run and not any(r["run_id"] == run for r in group):
            raise KeyError(run)
        return dict(
            result,
            item=item,
            runs=group,
            history=history,
            templates=templates(db, pid),
            run=journal_quality.detail(db, pid, run) if run else None,
            monitoring=journal_observation.report(db, pid, key, query),
        )


def choose(data, key, values):
    value = required(data, key)
    if value not in values:
        raise ValueError("Недопустимый выбор · " + key)
    return value


def link(db, pid, key, groups, body):
    target = body.get("target") or "I-" + uuid4().hex[:12]
    if body.get("target") and target not in groups or target == key:
        raise ValueError("Проверьте выбранный инцидент")
    mode = choose(body, "mode", ("move", "share", "merge", "remove"))
    old = {i["task_id"] for i in groups[key]}
    ids = sorted(old) if mode == "merge" else [required(body, "task_id")]
    if not set(ids) <= old:
        raise ValueError("Задача не относится к исходному инциденту")
    previous = {}
    for tid in ids:
        prior = sorted(k for k, g in groups.items() if any(i["task_id"] == tid for i in g))
        previous[tid] = prior
        new = set(prior)
        if mode != "share":
            new.remove(key)
        if mode != "remove":
            new.add(target)
        if not new:
            raise ValueError("Нельзя удалить последнюю связь задачи")
        db.execute("DELETE FROM journal_links WHERE project_id=? AND task_id=?", (pid, tid))
        db.executemany("INSERT INTO journal_links VALUES(?,?,?)", [(pid, tid, k) for k in new])
    return dict(
        mode=mode,
        previous=previous,
        target=None if mode == "remove" else target,
        task_ids=ids,
        reason=required(body, "reason"),
    )


def write(store, pid, body):
    from . import journal_observation, journal_quality

    key = required(body, "id")
    action = required(body, "action")
    request = required(body, "request_id")
    with store.transaction() as db:
        old = db.execute(
            "SELECT id,subject,action,data FROM journal_changes WHERE project_id=? AND request_id=?",
            (pid, request),
        ).fetchone()
        if old:
            if (old["subject"], old["action"]) != (key, action):
                raise ValueError("Этот запрос уже выполнен")
            return dict(id=old["id"], data=json.loads(old["data"]))
        if body.get("revision") != revision(db, pid):
            raise ValueError("Журнал изменился. Обновите запись перед сохранением.")
        groups = tasks(db, pid)
        if action == "undo":
            last = db.execute(
                "SELECT * FROM journal_changes WHERE project_id=? AND id=? AND action='link' AND subject=?",
                (pid, body.get("change"), key),
            ).fetchone()
            if not last:
                raise ValueError("Связь не найдена")
            prior = json.loads(last["data"])
            for tid, previous in prior["previous"].items():
                later = db.execute(
                    """SELECT 1 FROM journal_changes c,json_each(c.data,'$.task_ids') j
                  WHERE c.project_id=? AND c.id>? AND c.action IN ('link','undo') AND j.value=?""",
                    (pid, last["id"], tid),
                ).fetchone()
                if later:
                    raise ValueError("Для задачи есть более поздние изменения связей")
                db.execute("DELETE FROM journal_links WHERE project_id=? AND task_id=?", (pid, tid))
                db.executemany("INSERT INTO journal_links VALUES(?,?,?)", [(pid, tid, k) for k in previous])
            data = dict(change=last["id"], reason=required(body, "reason"), task_ids=prior["task_ids"])
        elif action in (
            "finding",
            "resolve",
            "improvement",
            "evaluate",
            "create_task",
            "associate",
            "conclusion",
        ):
            data = journal_quality.change(db, pid, groups, key, action, body)
        elif key not in groups:
            raise KeyError(key)
        elif action == "link":
            data = link(db, pid, key, groups, body)
        elif action == "assessment":
            data = dict(
                title=required(body, "title"),
                cause=required(body, "cause"),
                reason=required(body, "reason"),
                analysis=choose(
                    body,
                    "analysis",
                    ("research", "confirmed", "uncertain", "no_defect", "observe", "closed", "reopened"),
                ),
                observation=choose(
                    body,
                    "observation",
                    (
                        "unassigned",
                        "pending",
                        "collecting",
                        "insufficient",
                        "effective",
                        "candidate",
                        "recurrence",
                        "paused",
                    ),
                ),
                evidence=required(body, "evidence"),
                published=body.get("published") is True,
            )
        elif action == "deployment":
            data = {k: required(body, k) for k in ("environment", "component", "measured_at", "evidence")}
            data["revision"] = required(
                body, "release", optional=body.get("status") in ("unknown", "not_deployed")
            )
            data["runs"] = [i["run_id"] for i in groups[key] if i["run_id"]]
            data["fixes"] = [i["sha"] for i in groups[key] if i["sha"]]
            data.update(
                instance=required(body, "instance", optional=True),
                commit=required(body, "commit", optional=True),
                status=choose(body, "status", ("unknown", "not_deployed", "partial", "deployed", "rollback")),
            )
            datetime.fromisoformat(data["measured_at"])
        elif action in ("plan", "samples"):
            data = journal_observation.apply(db, pid, key, action, body)
        else:
            raise ValueError("Неизвестная операция журнала")
        change_id = append(db, pid, key, action, data, request)
        if action == "link" and data.get("target"):
            append(db, pid, data["target"], "linked", dict(source=key, change=change_id, **data), uuid4().hex)
        return dict(id=change_id, data=data)
