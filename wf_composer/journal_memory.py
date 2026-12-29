"""On-demand, project-scoped summaries. No other run's artifacts, task text or calls."""

from contextlib import closing
from datetime import datetime
import json

from . import factory_journal as journal


def available(ctx):
    return not ctx.state.get("factory", {}).get("isolated_history")


def access(ctx, args, meta, emit):
    if not available(ctx):
        return {"error": "Isolated run. Project history is unavailable."}
    pid = ctx.task["project_id"]
    op = args.get("action", "find")
    key = args.get("id")
    if set(args) - {"action", "id", "query", "offset", "reason"} or not isinstance(op, str):
        raise ValueError("Invalid project journal request")
    offset = args.get("offset", 0)
    if type(offset) is not int or offset < 0:
        raise ValueError("Invalid offset")
    store = ctx.engine.store
    with closing(store.connect()) as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='journal_links'").fetchone():
            return {"items": []}
        groups = journal.tasks(db, pid)
        ids = [x for x in groups if any(i["task_id"] == ctx.task["id"] for i in groups[x])]
        if op != "find" and key not in groups:
            raise ValueError("Unknown incident")
        published = {}
        releases = {}
        for e in journal.changes(db, pid, actions=["assessment", "deployment"]):
            if e["action"] == "deployment" and e["data"]["environment"] == "production":
                previous = releases.get(e["subject"])
                if (
                    not previous
                    or datetime.fromisoformat(e["data"]["measured_at"]).timestamp()
                    >= datetime.fromisoformat(previous["measured_at"]).timestamp()
                ):
                    releases[e["subject"]] = e["data"]
            if e["action"] == "assessment" and e["data"].get("published"):
                published.setdefault(e["subject"], []).append(dict(ref=e["id"], at=e["at"], **e["data"]))
        if op == "find":
            term = str(args.get("query", "")).casefold()
            rows = []
            for subject, group in groups.items():
                previous = [i for i in group if i["run_id"] and i["run_id"] != ctx.run_id]
                if not previous and subject not in published:
                    continue
                last = previous[-1] if previous else {}
                row = dict(
                    id=subject,
                    related=subject in ids,
                    profile=last.get("profile"),
                    field=last.get("field"),
                    title=(published.get(subject) or [{}])[-1].get("title"),
                    prior_runs=len(previous),
                    production_at_last_observation=releases.get(subject, {}).get("status", "unknown"),
                )
                if (
                    not term
                    or term
                    in journal.dump(
                        [
                            row,
                            published.get(subject),
                            [(i["evidence"], i["affected"], i["sha"], i["base_sha"]) for i in previous],
                        ]
                    ).casefold()
                ):
                    rows.append(row)
            rows.sort(key=lambda i: not i["related"])
        elif op == "read":
            rows = list(reversed(published.get(key, [])))
            if key in releases:
                rows.append(
                    dict(
                        production={
                            k: releases[key].get(k)
                            for k in ("component", "revision", "measured_at", "commit", "status")
                        }
                    )
                )
            for row in reversed(groups[key]):
                if row["run_id"] and row["run_id"] != ctx.run_id:
                    rows.append(
                        {
                            k: row[k]
                            for k in (
                                "run_id",
                                "number",
                                "created_at",
                                "status",
                                "diagnosis",
                                "review",
                                "route",
                                "outcome",
                                "affected",
                                "base_sha",
                                "sha",
                                "integrated",
                            )
                        }
                    )
        elif op == "fixes":
            deployments = sorted(
                [
                    e["data"]
                    for e in journal.changes(db, pid, key, actions=["deployment"])
                    if e["data"]["environment"] == "production"
                ],
                key=lambda d: datetime.fromisoformat(d["measured_at"]).timestamp(),
            )
            rows = [
                dict(
                    commit=i["sha"],
                    base=i["base_sha"],
                    integrated=bool(i["integrated"]),
                    production=next(
                        (
                            d["status"]
                            for d in reversed(deployments)
                            if (
                                d.get("commit") == i["sha"]
                                or (d["status"] == "not_deployed" and i["run_id"] in d.get("runs", []))
                            )
                        ),
                        "unknown",
                    ),
                    current_base=ctx.task.get("base_sha"),
                    task=i["number"],
                )
                for i in groups[key]
                if i["sha"]
            ]
            from .factory_evidence import commit_in_base

            for entry in rows:
                entry["included"] = (
                    True
                    if entry["current_base"]
                    and commit_in_base(ctx.workspace, entry["commit"], entry["current_base"])
                    else None
                )
        elif op == "observations":
            from .journal_observation import report

            data = report(db, pid, key, {})
            rows = (
                [dict(groups=data["groups"], updated=data["updated"], plan=data["plan"]["version"])]
                if data
                else []
            )
        elif op == "quality":
            relevant = {i["run_id"] for i in groups[key] if i["run_id"] and i["run_id"] != ctx.run_id}
            rows = [
                dict(
                    task=i["number"],
                    version=i["version"],
                    status=i["status"],
                    rejections=db.execute(
                        "SELECT count(*) FROM events WHERE run_id=? AND kind='phase_rejected'", (i["run_id"],)
                    ).fetchone()[0],
                )
                for i in groups[key]
                if i["run_id"] in relevant
            ]
        elif op == "propose":
            reason = journal.required(args, "reason")
            data = dict(meta, reason=reason, incident=key, call_id=getattr(ctx, "_journal_call", None))
            digest = journal.fingerprint({k: v for k, v in data.items() if k != "call_id"})
            data["key"] = digest
        else:
            raise ValueError("Unknown action")
    if op == "propose":
        with store.transaction() as con:
            row = con.execute(
                """SELECT id FROM events WHERE run_id=? AND kind='project_proposal'
                           AND json_extract(payload,'$.key')=?""",
                (ctx.run_id, digest),
            ).fetchone()
            if row:
                return dict(proposed=row["id"])
            eid = con.execute(
                """INSERT INTO events(run_id,task_id,story_id,phase,kind,payload,created_at)
                VALUES(?,?,?,?,?,?,?)""",
                (
                    ctx.run_id,
                    ctx.task["id"],
                    ctx.sid,
                    ctx.phase,
                    "project_proposal",
                    json.dumps(data, ensure_ascii=False),
                    journal.now(),
                ),
            ).lastrowid
        return dict(proposed=eid)
    page = journal.page(rows, {"offset": offset}, 10)
    emit(
        "story_access",
        dict(
            meta,
            tool="project_journal",
            operation=op,
            entry_id=key,
            offset=offset,
            count=len(page["rows"]),
            refs=[
                e.get("ref")
                or e.get("id")
                or e.get("run_id")
                or e.get("commit")
                or e.get("plan")
                or e.get("task")
                for e in page["rows"]
            ],
        ),
    )
    return dict(items=page["rows"], next_offset=page["next_offset"], total=page["total"])
