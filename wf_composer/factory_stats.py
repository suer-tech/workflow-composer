"""Per-run facts and per-processing counts. No prompts, document IDs or field values."""
from contextlib import closing
from hashlib import sha256
import json

from .engine_storage import dump
from .ocr_formats import NOTIFICATION_BOUNDARY, identifier, notification_tag, revision

ROUTES = {"normal":"Штатная обработка", "model_error":"Ошибка модели", "investigate":"Нужно исследование",
          "already_fixed":"Уже исправлено", "prompt":"Правка промпта", "local":"Локальная правка",
          "architecture":"Архитектурное изменение", "diagnostics":"Улучшить диагностику"}
DECISIONS = {"observe":"Наблюдать", "close_case":"Закрыто без правок", "develop":"Передано в разработку",
             "diagnostics":"Предложена диагностика", "inconclusive":"Причина не установлена"}
VERDICTS = ("confirmed","no_defect","uncertain")


def _notification(text):
    # Templates can include examples. Only index the original notification.
    _, boundary, source = text.partition(NOTIFICATION_BOUNDARY)
    return (source if boundary else text).strip().splitlines()


def _notification_field(text, profile=None):
    lines = _notification(text)
    for line in lines:
        # The typed suffix has a stable schema, the translated title does not.
        label, sep, suffix = line.rpartition("·")
        if sep and label.strip().startswith(("🔴", "🟠")):
            kind, _, field = suffix.strip().partition(":")
            if identifier(kind) and identifier(field, 120, "."):
                return field
    if profile == "rtk" and lines:
        # Legacy RTK delivery has a quoted profile label instead of a field ID.
        title = lines[0].removeprefix(notification_tag(lines[0])).lstrip()
        if title.startswith(("🔴", "🟠")):
            _, quote, field = title.rpartition("«")
            if quote and field == "Номер дела»":
                return "case_number"
    return ""


def _profile(text):
    for number, line in enumerate(_notification(text)):
        parts = line.split("·")
        if len(parts) >= 3 and (not number or notification_tag(parts[0])) and identifier(parts[1].strip(), 48, "-"):
            return parts[1].strip()
        # Older deliveries include the profile token in the metadata row.
        if len(parts) > 1:
            tokens = parts[0].lower().split()
            if tokens and tokens[-1] in ("rtk", "rtk1", "rtk2", "rtk3"):
                return tokens[-1]
    return ""


def repair_fields(db):
    """Reindex the derived label only. Preserve run history, decisions and signals."""
    for row in db.execute("""SELECT o.run_id,o.field,e.detail,o.profile FROM factory_observations o
        JOIN runs r ON r.run_id=o.run_id JOIN factory_events e ON e.task_id=r.task_id AND e.project_id=o.project_id
        WHERE e.status IN ('accepted','finding') AND e.detail IS NOT NULL
        AND json_extract(r.state_json,'$.route_facts.target_field') IS NULL"""):
        field = _notification_field(row[2], row[3])
        if field and field != row[1]:
            db.execute("UPDATE factory_observations SET field=? WHERE run_id=?", (field,row[0]))


def install(db):
    existing = db.execute("SELECT 1 FROM sqlite_master WHERE name='factory_observations'").fetchone()
    db.execute("""CREATE TABLE IF NOT EXISTS factory_observations(
        run_id TEXT PRIMARY KEY REFERENCES runs(run_id) ON DELETE CASCADE,
        project_id TEXT NOT NULL, case_key TEXT NOT NULL, version INTEGER, profile TEXT, field TEXT,
        revision TEXT, base TEXT, diagnosis TEXT, route TEXT, review TEXT, outcome TEXT,
        signals TEXT NOT NULL, legacy INTEGER NOT NULL DEFAULT 0)""")
    db.execute("""CREATE INDEX IF NOT EXISTS factory_observed_cases
                  ON factory_observations(project_id,case_key)""")
    if existing:
        repair_fields(db)
        return
    # Import facts explicitly recorded by earlier versions. A continuation isn't a diagnosis.
    for row in db.execute("""SELECT r.run_id,r.state_json FROM runs r JOIN factory_tasks f ON f.task_id=r.task_id
            WHERE EXISTS (SELECT 1 FROM events e WHERE e.run_id=r.run_id AND e.kind='ocr_diagnosis')"""):
        state = json.loads(row["state_json"])
        if not state.get("factory"):
            continue
        diagnosis, review = None, None
        for event in db.execute("""SELECT kind,json_extract(payload,'$.verdict') FROM events
                WHERE run_id=? AND kind IN ('ocr_diagnosis','ocr_review') ORDER BY id""",(row["run_id"],)):
            if event[0]=="ocr_diagnosis":
                diagnosis, review = event[1], None
            else:
                review = event[1]
        if review and not state.get("route_facts"):
            state["route_facts"] = legacy_facts(db,row["run_id"],diagnosis)
        closed = (state.get("delivery") or {}).get("status")=="no_defect"
        save(db,row["run_id"],state,diagnosis=diagnosis,review=review,
             outcome="close_case" if closed else None,legacy=True)


def legacy_facts(db,rid,diagnosis):
    # Only the adapter's typed observations, never parse model prose or document fragments.
    event=db.execute("""SELECT json_extract(payload,'$.request.parts') FROM events
        WHERE run_id=? AND kind='call_started' AND json_extract(payload,'$.request.stage')='ocr_gate'
        ORDER BY id DESC LIMIT 1""",(rid,)).fetchone()
    if event:
        parts=json.loads(event[0] or "[]")
        for part in parts if isinstance(parts,list) else ():
            if isinstance(part,dict) and part.get("label")=="Результат фазы" and part.get("source")=="Диагностика OCR":
                try:
                    output=json.loads(part["text"])
                except (ValueError,TypeError,KeyError):
                    continue
                if isinstance(output,dict) and output.get("verdict")==diagnosis:
                    return measurements(output.get("observations"))
    return {}


def measurements(facts):
    """Whitelisted, typed records only, including during upgrades from old logs."""
    facts=facts if isinstance(facts,dict) else {}
    versions=facts.get("event_revisions")
    versions=[v for v in versions if revision(v)] if isinstance(versions,list) else []
    fields=facts.get("field_checks")
    signals={}
    for k,v in (fields.items() if isinstance(fields,dict) else ()):
        if not isinstance(v,dict) or not identifier(k):
            continue
        row={key:v[key] for key in ("issue","null") if type(v.get(key)) is bool}
        if type(v.get("retries")) is int and v["retries"]>=0:
            row["retries"]=v["retries"]
        if v.get("presence") in ("present","absent","uncertain","unavailable","no_text","blocked"):
            row["presence"]=v["presence"]
        for key in ("probability","threshold"):
            if type(v.get(key)) in (int,float) and 0<=v[key]<=1:
                row[key]=v[key]
        if row:
            signals[k]=row
    return dict(field_checks=signals,event_revisions=versions)


def case_key(task):
    return sha256((task["project_id"]+":"+(task.get("followup_key") or task.get("ocr_run_id") or task["id"])).encode()).hexdigest()


def signature(task, facts, *, statistics=True):
    # For older cases only use the typed notification tags, never free-form titles.
    text = task.get("prompt","")
    profile = facts.get("profile")
    if not identifier(profile, 48, "-"):
        profile = _profile(text)
    fields = facts.get("field_checks",{})
    target = facts.get("target_field")
    if identifier(target) and target in fields:
        return profile, target
    target = _notification_field(text, facts.get("profile") if statistics else None)
    if target:
        return profile,target
    if not statistics:
        return profile, ""
    affected = [key for key, check in fields.items() if check.get("issue")]
    candidates = affected or list(fields)
    return profile, candidates[0] if len(candidates) == 1 else ""


def save(db,rid,state,*,diagnosis=None,review=None,outcome=None,legacy=False):
    task=state["task"]
    facts=state.get("route_facts",{})
    decision=state.get("routing",{})
    profile,field=signature(task,facts)
    safe=measurements(facts)
    signals=safe["field_checks"]
    versions=safe["event_revisions"]
    route=decision.get("route")
    review=review or decision.get("review")
    outcome=outcome or decision.get("outcome")
    diagnosis=diagnosis or decision.get("diagnosis") or facts.get("verdict")
    if outcome=="inconclusive":
        diagnosis="uncertain"
    db.execute("""INSERT INTO factory_observations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(run_id) DO UPDATE SET profile=excluded.profile,field=excluded.field,
        revision=excluded.revision,diagnosis=excluded.diagnosis,route=excluded.route,
        review=excluded.review,outcome=excluded.outcome,signals=excluded.signals,legacy=excluded.legacy""",
        (rid,task["project_id"],case_key(task),state["factory"].get("version"),profile,field,
         versions[0] if len(versions)==1 else None,(task.get("base_sha") or "")[:12],
         diagnosis if diagnosis in VERDICTS else None,route if route in ROUTES else None,
         review if review in ("pass","reject") else None,outcome if outcome in DECISIONS else None,
         dump(signals),int(legacy)))


def record(db,rid,state,kind,payload):
    if kind=="ocr_diagnosis":
        save(db,rid,state,diagnosis=payload["verdict"])
    elif kind=="ocr_review":
        save(db,rid,state,review=payload["verdict"])
    elif kind in ("route_proposed","route_checked","route_selected"):
        save(db,rid,state)
    elif ((kind=="decision" and payload.get("action")=="close_case") or
          (kind=="done" and (state.get("delivery") or {}).get("status")=="no_defect")):
        db.execute("UPDATE factory_observations SET outcome='close_case' WHERE run_id=?",(rid,))


# Rank by start time, never by the latest tool invocation. A replay replaces the
# previous assessment of the same case in totals but preserves the audit trail.
CASES="""WITH history AS (
    SELECT o.*,r.status,r.task_id,r.created_at,ROW_NUMBER() OVER
    (PARTITION BY o.case_key ORDER BY r.created_at DESC,r.rowid DESC) AS position
    FROM factory_observations o JOIN runs r ON r.run_id=o.run_id WHERE o.project_id=?
) """


def prior(store,task,facts):
    profile,field=signature(task,facts,statistics=False)
    if not profile or not field:
        return {}
    with closing(store.connect()) as db:
        rows=db.execute(CASES+"""SELECT route,outcome,diagnosis,review,COUNT(*) n FROM history
            WHERE position=1 AND case_key<>? AND profile=? AND field=? GROUP BY route,outcome,diagnosis,review""",
            (task["project_id"],case_key(task),profile,field))
        return dict(profile=profile,field=field,previous=[dict(r) for r in rows])


def overview(store,pid,offset=0):
    with closing(store.connect()) as db, db:
        db.execute("BEGIN")
        counts=db.execute(CASES+"""SELECT COUNT(*) runs,COUNT(DISTINCT case_key) cases,
            COALESCE(SUM(position=1 AND outcome='observe'),0) observed,
            COALESCE(SUM(position=1 AND outcome='develop'),0) development,
            COALESCE(SUM(position=1 AND outcome IS NULL),0) pending
            FROM history""",(pid,)).fetchone()
        groups=[dict(r) for r in db.execute(CASES+"""SELECT profile,field,COUNT(*) cases,
            SUM(CASE WHEN outcome='observe' AND route='model_error' AND review='pass' THEN 1 ELSE 0 END) model_errors,
            SUM(CASE WHEN diagnosis='uncertain' THEN 1 ELSE 0 END) uncertain
            FROM history WHERE position=1 GROUP BY profile,field ORDER BY cases DESC,profile,field""",(pid,))]
        rows=[dict(r) for r in db.execute(CASES+"""SELECT h.run_id,h.task_id,t.number,h.status,h.created_at,h.position,
            h.version,h.profile,h.field,h.revision,h.base,h.diagnosis,h.route,h.review,h.outcome,h.legacy,h.signals
            FROM history h JOIN tasks t ON t.id=h.task_id
            ORDER BY h.created_at DESC,h.run_id LIMIT 40 OFFSET ?""",(pid,max(0,offset)))]
        for row in rows:
            row["signal"]=json.loads(row.pop("signals")).get(row["field"],{})
        return dict(counts=dict(counts),groups=groups,rows=rows,routes=ROUTES,outcomes=DECISIONS)
