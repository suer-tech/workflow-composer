"""Read-only projections over the engine call ledger and historical model pricing."""

from bisect import bisect_right
import json
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, localcontext
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


_GROUP_COLUMNS = {
    "agent": "agent_name", "story": "story_id", "task": "task_id", "project": "project_id",
    "phase": "phase", "model": "model",
}


def _utc(value):
    if isinstance(value, str):
        if len(value) == 10:
            value = date.fromisoformat(value)
        else:
            value = datetime.fromisoformat(value)
    if isinstance(value, date) and not isinstance(value, datetime):
        value = datetime.combine(value, time.min, tzinfo=timezone.utc)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("Provide a date or datetime with a UTC offset")
    return value.astimezone(timezone.utc)


def _rate(value):
    if isinstance(value, (bool, float)) or not isinstance(value, (Decimal, int, str)):
        raise ValueError("Use a decimal string or integer for a tariff")
    try:
        amount = Decimal(value)
    except InvalidOperation as error:
        raise ValueError("Invalid tariff") from error
    if not amount.is_finite() or amount < 0:
        raise ValueError("Tariffs must be finite and nonnegative")
    # Bound both integer and fractional digits before formatting external inputs.
    if amount.adjusted() > 12 or amount.as_tuple().exponent < -18:
        raise ValueError("Tariff is outside the supported decimal precision")
    return format(amount, "f")


def _date(value):
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise ValueError("Use a local calendar date")


def _bucket(day, period):
    if period == "month":
        return day.isoformat()[:7]
    if period == "week":
        day -= timedelta(days=day.weekday())
    return day.isoformat()


def _project_day(instant, name):
    try:
        zone = ZoneInfo(name) if name else None
    except ZoneInfoNotFoundError as error:
        raise ValueError(f"Unknown project time zone: {name}") from error
    return instant.astimezone(zone).date()


def _return_counts(con, filters, start, end):
    """Count actual backward transitions, including one per batch returned at Approve."""
    counts = dict(verify=0, review=0, approve=0)
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'").fetchone():
        return counts
    # Phase completion and its transition are committed together. A change of
    # Story, a clean Review round or a retry at the same gate is not a return.
    conditions = ["e.kind IN ('phase_completed','phase_rejected','transition')", *(f"r.{key}=?" for key in filters)]
    query = """SELECT e.run_id, e.story_id, e.phase, e.kind, e.created_at, p.timezone
               FROM runs r JOIN events e ON e.run_id=r.run_id
               JOIN projects p ON p.id=r.project_id WHERE """
    previous = None
    for event in con.execute(query + " AND ".join(conditions) + " ORDER BY e.run_id, e.id",
                             list(filters.values())):
        if event["kind"] in ("phase_completed","phase_rejected"):
            previous = event
            continue
        source, previous = previous, None
        if source is None or source["run_id"] != event["run_id"]:
            continue
        origin, target = source["phase"], event["phase"]
        if origin == "approve":
            if target not in ("enrich", "architect", "plan", "build"):
                continue
        elif not (origin in ("verify", "review") and target in ("build", "architect")
                  and source["story_id"] == event["story_id"]):
            continue
        if start or end:
            day = _project_day(_utc(event["created_at"]), event["timezone"])
            if (start and day < start) or (end and day >= end):
                continue
        counts[origin] += 1
    return counts


def _metrics():
    return dict(calls=0, cached_input_tokens=0, partial_calls=[], input_tokens=0, output_tokens=0, unknown_input_calls=0,
                unknown_output_calls=0, known_cost_usd=Decimal(0), cost_complete=True)


def _price(row, tariff):
    if tariff is None:
        return Decimal(0), False
    normal, output, cached = tariff
    incoming, outgoing, hits = row["input_tokens"], row["output_tokens"], row["cached_input_tokens"]
    cost = Decimal(0)
    complete = True
    if outgoing is None:
        complete = False
    else:
        cost += outgoing * output
    if incoming is None:
        complete = False
        if hits is not None:
            cost += hits * cached
    elif normal == cached or incoming == 0:
        cost += incoming * normal
    elif hits is None:
        complete = False
    elif 0 <= hits <= incoming:
        cost += (incoming - hits) * normal + hits * cached
    else:
        complete = False
    return cost / 1000, complete


def _count(metrics, row, cost, complete):
    metrics["calls"] += 1
    metrics["cached_input_tokens"] += row["cached_input_tokens"] or 0
    partial = row["partial"]
    if partial:
        metrics["partial_calls"].append({"number":row["number"],"status":row["status"],"phase":row["phase"]})
        complete = False
    for direction in ("input", "output"):
        key = direction + "_tokens"
        if row[key] is None or row["incomplete_turn"]:
            metrics["unknown_" + direction + "_calls"] += 1
        if row[key] is not None:
            metrics[key] += row[key]
    metrics["known_cost_usd"] += cost
    metrics["cost_complete"] &= complete


def _json(metrics):
    return {**metrics, "known_cost_usd": format(metrics["known_cost_usd"], "f")}


class AnalyticsService:
    def __init__(self, store):
        self.store = store
        with closing(store.connect()) as con, con:
            con.execute("""CREATE TABLE IF NOT EXISTS tariffs (
                model TEXT NOT NULL, effective_from TEXT NOT NULL,
                input_rate TEXT NOT NULL, output_rate TEXT NOT NULL, cached_rate TEXT NOT NULL,
                PRIMARY KEY (model, effective_from)
            )""")

    def tariffs(self):
        with closing(self.store.connect()) as con:
            return [dict(row) for row in con.execute("""
                SELECT model, effective_from, input_rate AS input_usd_per_1k,
                       output_rate AS output_usd_per_1k, cached_rate AS cached_input_usd_per_1k
                FROM tariffs ORDER BY model, effective_from DESC""")]

    def add_tariff(self, model, effective_from, input_usd_per_1k, output_usd_per_1k,
                   *, cached_input_usd_per_1k=None):
        if not isinstance(model, str) or not model.strip():
            raise ValueError("A model is required")
        effective = _utc(effective_from).isoformat(timespec="microseconds")
        normal, output = _rate(input_usd_per_1k), _rate(output_usd_per_1k)
        cached = normal if cached_input_usd_per_1k is None else _rate(cached_input_usd_per_1k)
        with closing(self.store.connect()) as con, con:
            con.execute("""INSERT INTO tariffs VALUES(?,?,?,?,?)
                           ON CONFLICT(model,effective_from) DO NOTHING""",
                        (model, effective, normal, output, cached))
            row = con.execute("""SELECT input_rate, output_rate, cached_rate FROM tariffs
                                 WHERE model=? AND effective_from=?""", (model, effective)).fetchone()
            if tuple(map(Decimal, row)) != tuple(map(Decimal, (normal, output, cached))):
                raise ValueError("Tariff already exists for this model and effective time")

    def summary(self, *, group_by="phase", period="day", project_id=None, task_id=None,
                run_id=None, story_id=None, agent=None, start=None, end=None, include_returns=False):
        if group_by not in (*_GROUP_COLUMNS, "period"):
            raise ValueError("Unknown group_by")
        if period not in ("day", "week", "month"):
            raise ValueError("Unknown calendar period")
        start = None if start is None else _date(start)
        end = None if end is None else _date(end)
        if start is not None and end is not None and start > end:
            raise ValueError("start must be on or before end")
        filters = {"project_id": project_id, "task_id": task_id, "story_id": story_id,
                   "run_id": run_id}
        filters = {name: value for name, value in filters.items() if value is not None}
        conditions = ["(c.finished_at IS NOT NULL OR c.status='running')", *(f"c.{name}=?" for name in filters)]

        total, groups = _metrics(), {}
        with closing(self.store.connect()) as con, localcontext() as arithmetic:
            # SQLite counts have at most 19 digits, rates at most 13+18 digits.
            arithmetic.prec = 84
            con.execute("BEGIN")
            if include_returns:
                # Approve may return several stories at once, independently of any agent call.
                if agent is not None or story_id is not None:
                    raise ValueError("Return counts require a project, task or run scope")
                returns = _return_counts(con, filters, start, end)
            if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='calls'").fetchone():
                columns = {row["name"] for row in con.execute("PRAGMA table_info(calls)")}
                agent_name = "COALESCE(c.agent,c.role)" if "agent" in columns else "c.role"
                params = list(filters.values())
                if agent is not None:
                    conditions.append(f"{agent_name}=?")
                    params.append(agent)
                query = f"""SELECT c.*, {agent_name} AS agent_name, p.timezone AS project_timezone
                            FROM calls c LEFT JOIN projects p ON p.id=c.project_id WHERE """
                query += " AND ".join(conditions)
                revisions = {}
                for row in con.execute("SELECT * FROM tariffs ORDER BY model, effective_from"):
                    times, rates = revisions.setdefault(row["model"], ([], []))
                    times.append(_utc(row["effective_from"]))
                    rates.append(tuple(Decimal(row[k]) for k in ("input_rate", "output_rate", "cached_rate")))
                has_events = con.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone()
                for source in con.execute(query, params):
                    row = dict(source)
                    instant = _utc(row["finished_at"] or row["started_at"])
                    row["partial"] = row["status"] in ("running", "interrupted") or any(
                        row[k] is None for k in ("input_tokens","output_tokens"))
                    row["incomplete_turn"] = row["status"] in ("running","interrupted")
                    if has_events and (row["partial"] or row["status"] == "failed"):
                        event = con.execute("""SELECT json_extract(payload,'$.total') FROM events
                            WHERE run_id=? AND kind='context_usage' AND json_extract(payload,'$.call_id')=?
                            ORDER BY id DESC LIMIT 1""",(row["run_id"], row["call_id"])).fetchone()
                        if event and event[0]:
                            totals = json.loads(event[0])
                            for name in ("input_tokens","cached_input_tokens","output_tokens"):
                                if row[name] is None:
                                    row[name] = totals.get(name)
                            row["partial"] = row["incomplete_turn"] = True
                    if row["partial"]:
                        row["number"] = con.execute("""SELECT COUNT(*) FROM calls
                            WHERE run_id=? AND rowid<=(SELECT rowid FROM calls WHERE call_id=?)""",
                            (row["run_id"],row["call_id"])).fetchone()[0]
                    if start or end or group_by == "period":
                        day = _project_day(instant, row["project_timezone"])
                        if (start and day < start) or (end and day >= end):
                            continue
                    key = _bucket(day, period) if group_by == "period" else row[_GROUP_COLUMNS[group_by]]
                    parent_task = row["task_id"] if group_by == "story" else None
                    metrics = groups.setdefault((parent_task, key), _metrics())
                    times, rates = revisions.get(row["model"], ((), ()))
                    index = bisect_right(times, instant) - 1
                    cost, complete = _price(row, rates[index] if index >= 0 else None)
                    _count(total, row, cost, complete)
                    _count(metrics, row, cost, complete)
        result = []
        for parent_task, key in sorted(groups, key=lambda pair: tuple(v or "" for v in pair)):
            item = {"key": key, **_json(groups[parent_task, key])}
            if group_by == "story":
                item["task_id"] = parent_task
            result.append(item)
        summary = {"total": _json(total), "groups": result}
        if include_returns:
            summary["returns"] = returns
        return summary
