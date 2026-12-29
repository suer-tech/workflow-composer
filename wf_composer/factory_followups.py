"""An accepted, independent finding becomes a new factory task with its own scope."""
from hashlib import sha256
import json
import time

from . import factory_ledger, projects
from .engine_storage import dump, record, tx
from .factory_flow import PENDING
from .ocr_source import redact


PROPOSE = """Отдельно оцени сопутствующие дефекты из материалов Enrich, даже если исходный симптом
уже устранён. Предлагай только самостоятельные проблемы с подтверждённым последствием в текущем коде.
Не дублируй основную задачу, её подзадачи и уже исправленные ошибки. Не создавай работу из предположений.
Добавь в JSON поле follow_ups — массив объектов {"key":"стабильный ключ причины","title":"краткое название",
"description":"факт, место в коде, последствие, как воспроизвести и проверить исправление"}.
Если таких дефектов нет, верни пустой массив. Не включай исходные документы, значения полей и секреты."""

CHECK = """Проверь каждое предложение follow_ups независимо от основного маршрута. Оцени, есть ли
подтверждённое последствие в текущем коде и нужна ли отдельная задача. Добавь в JSON follow_ups со списком
{"id":"id предложения","decision":"create|skip","reason":"основание"} по каждому предложению.
create — отдельный подтверждённый дефект, skip — дубль, гипотеза, уже решённая или входящая в основную
задачу проблема. Решение по сопутствующей задаче само по себе не требует отклонения основного маршрута."""

CHILD = """Это отдельная задача по сопутствующему дефекту. Исходная обработка служит источником
доказательств. Оцени именно поставленную проблему на текущей базе. Решение по исходному симптому
не определяет вывод по этой задаче. Не предлагай новые сопутствующие задачи."""


def _text(value):
    return redact(value).strip() if isinstance(value, str) and "\x00" not in value else ""


def proposals(items):
    result = []
    for item in items if isinstance(items, list) else ():
        if not isinstance(item, dict):
            continue
        fields = {k: _text(item.get(k)) for k in ("key", "title", "description")}
        if all(fields.values()):
            result.append(dict(id=f"f{len(result)+1}", **fields))
    return result


def reviewed(proposed, votes):
    """Only one explicit, reasoned vote for the assigned ID can authorize a task."""
    votes = [v for v in votes if isinstance(v, dict)] if isinstance(votes, list) else []
    result = []
    for item in proposed:
        matches = [v for v in votes if v.get("id") == item["id"]]
        vote = matches[0] if len(matches) == 1 else {}
        reason = _text(vote.get("reason"))
        decision = vote.get("decision")
        if not reason or decision not in ("create", "skip"):
            decision, reason = "skip", "Нет однозначного решения судьи по этой находке."
        result.append(dict(item, decision=decision, reason=reason))
    return result


def attach_source(db, task, fingerprint):
    # A follow-up never owns the notification's delivery or its subsequent supplements.
    parent = db.execute("""SELECT t.id, json_extract(r.state_json,'$.task.ocr_run_id') AS source
        FROM factory_events e JOIN tasks t ON t.id=e.reason AND e.project_id=t.project_id
        JOIN runs r ON r.task_id=t.id AND r.project_id=t.project_id
        WHERE e.task_id=? AND e.project_id=? AND e.status='follow_up' AND r.created_at IS NOT NULL
        ORDER BY r.rowid DESC LIMIT 1""", (task["id"],task["project_id"])).fetchone()
    if not parent:
        raise ValueError("Не найдена исходная задача для сопутствующего дефекта.")
    task.update(parent_task_id=parent["id"], followup_key=fingerprint)
    if parent["source"]:
        task["ocr_run_id"] = parent["source"]


def _insert(db, task, item):
    title = " ".join(item["title"].split())
    review = ("Заключение судьи\n" + item["reason"] if item.get("reason") else
              "Предложение Verify. Независимая проверка не проводилась. Сверь дефект с текущей версией.")
    prompt = (title + "\n\n" + CHILD + "\n\nИсходная задача · " + task["id"] +
              "\n\n" + item["description"] + "\n\n" + review)
    return projects.insert_task(db, task["project_id"], prompt, slug=title)["id"]


def _create(db, ctx, item, options):
    task = ctx.task
    pid, parent = task["project_id"], task["id"]
    source = task.get("ocr_run_id") or parent
    branch = task.get("base_branch") or db.execute(
        "SELECT branch FROM factory_tasks WHERE task_id=?", (parent,)).fetchone()[0]
    key = dump([source, branch, item["key"].casefold()])
    fingerprint = "followup:" + sha256(key.encode()).hexdigest()
    found = db.execute("SELECT task_id FROM factory_tasks WHERE project_id=? AND fingerprint=?",
                       (pid, fingerprint)).fetchone()
    if found:
        return found[0], "existing"
    if db.execute("SELECT count(*) " + PENDING, (pid,)).fetchone()[0] >= options["queue_limit"]:
        return None, "queue_full"
    child = _insert(db, task, item)
    now = time.time()
    check = db.execute("""INSERT INTO factory_checks(project_id,started,ended,status,model,detail)
        VALUES(?,?,?,'done',?,?)""", (pid, now, now, getattr(ctx, "phase", "enrich").capitalize(), "Сопутствующий дефект · " + parent)).lastrowid
    auto = (item.get("decision") == "create" and ctx.state["factory"].get("automation") == "auto" and options.get("automation") == "auto"
            and options["mode"] == "launch" and options["phase_enabled"])
    status = "queued" if auto else "created"
    db.execute("INSERT INTO factory_tasks VALUES(?,?,?,?,?,NULL,?)", (pid, fingerprint, check, child, status, branch))
    # Keep the workflow, prompts and permissions the operator approved for this investigation.
    db.execute("INSERT OR REPLACE INTO workflow_configs(task_id,config_json) VALUES(?,?)", (child, dump(ctx.config)))
    db.execute("INSERT INTO factory_pins SELECT ?,version FROM factory_pins WHERE task_id=?", (child,parent))
    db.execute("INSERT INTO factory_task_policy SELECT ?,revision FROM factory_task_policy WHERE task_id=?", (child,parent))
    factory_ledger.event(db, pid, "follow_up", item["title"], task=child, check=check, reason=parent)
    return child, status


def select(ctx, proposal, action, actor):
    """Persist final routing and task links atomically, including after a human resume."""
    outcome = dict(proposal, outcome=action, decided_by=actor)
    accepted = (proposal["review"] == "pass" and not proposal["blockers"] and
                action != "inconclusive" and not ctx.task.get("followup_key"))
    follow_ups = [dict(x) for x in proposal.get("follow_ups", [])]
    if follow_ups:
        outcome["follow_ups"] = follow_ups
    state = dict(ctx.state, routing=outcome)
    with tx(ctx.engine.store) as db:
        events = []
        if accepted and follow_ups:
            options = json.loads(db.execute("SELECT options FROM factory_settings WHERE project_id=?",
                                           (ctx.task["project_id"],)).fetchone()[0])
            for item in follow_ups:
                if item["decision"] != "create":
                    continue
                child, status = _create(db, ctx, item, options)
                item.update(task_id=child, status=status)
                events.append(dict(task_id=child, source_task_id=ctx.task["id"], title=item["title"], status=status))
        record(db, ctx.run_id, state, "route_selected", outcome)
        for event in events:
            record(db, ctx.run_id, state, "follow_up", event)
    proposal.update(outcome)

def attach_project_source(db, task):
    """Regular project drafts have no factory policy or intake event."""
    row = db.execute("""SELECT task_id, json_extract(payload,'$.project_key') FROM events
                        WHERE kind='follow_up' AND json_extract(payload,'$.task_id')=?
                        AND json_extract(payload,'$.project_key') IS NOT NULL LIMIT 1""", (task["id"],)).fetchone()
    if row:
        task.update(parent_task_id=row[0], followup_key=row[1])


def from_verify(ctx, proposed, reviews):
    """Keep proposals separate from the route. Only independent approval can enable automatic work."""
    if ctx.task.get("followup_key"):
        return
    if ctx.config["phases"]["verify"]["gate"]["mode"] in ("agent", "hybrid"):
        decisions = [reviewed(proposed, r.get("follow_ups")) for r in reviews if r.get("verdict") == "pass"]
        if not decisions or len(decisions) != len(reviews):
            return
        items = [group[0] for group in zip(*decisions) if all(v["decision"] == "create" for v in group)]
    else:
        items = proposed
    if not items:
        return
    parent = ctx.task["id"]
    with tx(ctx.engine.store) as db:
        if ctx.state.get("factory"):
            options = json.loads(db.execute("SELECT options FROM factory_settings WHERE project_id=?",
                                            (ctx.task["project_id"],)).fetchone()[0])
        for item in items:
            event = {"source_task_id": parent, "title": item["title"]}
            if ctx.state.get("factory"):
                child, status = _create(db, ctx, item, options)
            else:
                # The event and the unstarted project task commit together. Reuse
                # the same draft across retries, other Stories and run restarts.
                key = sha256(item["key"].casefold().encode()).hexdigest()
                existing = db.execute("""SELECT t.id FROM events e JOIN tasks t ON t.id=json_extract(e.payload,'$.task_id')
                    WHERE e.kind='follow_up' AND e.task_id=? AND json_extract(e.payload,'$.project_key')=?
                      AND t.project_id=? LIMIT 1""", (parent, key, ctx.task["project_id"])).fetchone()
                child, status = (existing[0], "existing") if existing else (_insert(db, ctx.task, item), "created")
                event.update(project_key=key)
            record(db, ctx.run_id, ctx.state, "follow_up", dict(event, task_id=child, status=status))
