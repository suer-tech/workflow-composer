"""Keep rejected versions for the audit trail without promoting them to deliverables."""
from difflib import unified_diff


def current_outputs(state):
    latest = {}
    for entry in state.get("results", []):
        key = entry["phase"], entry.get("story_id")
        if entry.get("outcome") not in {"rejected", "pending"}:
            latest[key] = entry
    return list(latest.values())


def decide_output(ctx, outcome, reason=""):
    for entry in reversed(ctx.state["results"]):
        if entry.get("attempt_id") == ctx.item["id"]:
            entry.update(outcome=outcome, reviews=ctx.item.get("reviews", []), reason=reason)
            if ctx.item.get("revision_of"):
                entry["revision_of"] = ctx.item["revision_of"]
            break


def recommendations(ctx, *, included=()):
    """Only carry open, advisory findings to the next executor in this scope."""
    for entry in reversed(current_outputs(ctx.state)):
        if entry.get("story_id") not in (ctx.sid, None):
            continue
        if entry["phase"] == ctx.phase and not ctx.item.get("gate_accepted"):
            continue
        if ctx.sid and entry.get("hierarchy_advice"):
            return "Story · Судья — " + entry["hierarchy_advice"]
        return "\n".join(f"{entry['phase']} · {r['reviewer']} — {r['feedback']}"
                         for r in entry.get("reviews", []) if r.get("findings") and not r.get("scope") and
                         r.get("verdict") == "pass" and r.get("feedback") and r["feedback"] not in included)
    return ""


def history(state, db=None, run_id=None):
    # Older runs only stored the gate verdict in the private call record.
    import json
    legacy = {}
    if db is not None and any("outcome" not in entry for entry in state.get("results", [])):
        for event in db.execute("""SELECT c.attempt_id,c.agent,json_extract(e.payload,'$.request.response')
                FROM events e JOIN calls c ON c.run_id=e.run_id AND c.call_id=json_extract(e.payload,'$.call_id')
                WHERE e.run_id=? AND e.kind='call_started' AND json_extract(e.payload,'$.request.stage')='gate'
                AND c.status='ok' ORDER BY e.id""", (run_id,)):
            try:
                raw = json.loads((event[2] or "").strip().removeprefix("```json").removesuffix("```"))
                if raw.get("verdict") in ("pass","reject"):
                    legacy.setdefault(event[0],[]).append(dict(reviewer=event[1], verdict=raw["verdict"],
                                                           feedback=str(raw.get("feedback",""))))
            except (ValueError,AttributeError):
                continue
    active = {id(r) for r in current_outputs(state)}
    rows, prior = [], {}
    for i, entry in enumerate(state.get("results", []), 1):
        key = entry["phase"], entry.get("story_id")
        row = dict(number=i, phase=key[0], story=key[1], attempt=entry.get("attempt_id"),
                   status=entry.get("outcome", "legacy"), current=id(entry) in active,
                   reason=entry.get("reason", ""), reviews=entry.get("reviews", []))
        if row["status"]=="legacy" and row["attempt"] in legacy:
            row["reviews"]=legacy[row["attempt"]]
            if not row["current"] and any(r["verdict"]=="reject" for r in row["reviews"]):
                row["status"]="rejected"
        text = entry["result"].get("text") if isinstance(entry["result"], dict) else None
        if text:
            if key in prior:
                row["diff"] = "\n".join(unified_diff(prior[key].splitlines(), text.splitlines(),
                                                     "предыдущая", "текущая", lineterm=""))
            prior[key] = text
        rows.append(row)
    return rows


def _references(story, key, prefixes):
    # Older cards only stored inline IDs. These labels affect reports, never execution.
    values = story.get(key)
    if values is None:
        values = []
        tokens = story.get("description", "").replace("§ ", "§").replace(",", " ").replace(";", " ")
        for token in tokens.split():
            token = token.strip("().:[]{}*`")
            for prefix in prefixes:
                if token.startswith(prefix):
                    start = token[len(prefix):].replace("–", "-").partition("-")[0]
                    if all(part.isdecimal() for part in start.split(".")):
                        values.append(token)
                    break
    return ", ".join(dict.fromkeys(values)) or "Не указано"


def traceability(state):
    """Distinguish planned test references from results observed for the whole Story."""
    stories=state.get("stories", [])
    if not stories or not state.get("hierarchical"):
        return []
    evidence={(r["story_id"],r["phase"]):r for r in current_outputs(state) if r.get("story_id")}
    lines=["## Требования и проверки", "",
           "Команды подтверждают результат Story в целом. Покрытие отдельных требований требует свидетельств по каждому сценарию.", "",
           "| Пункт ТЗ | Решение | Story | План проверки | Доказательство |",
           "| --- | --- | --- | --- | --- |"]
    for s in stories:
        sid=s["id"]
        requirement = _references(s, "requirement_ids", ("§", "AC-", "REQ-", "R"))
        tests = _references(s, "test_ids", ("T",))
        decisions = _references(s, "decision_ids", ("D", "ADR-"))
        answer=state.get("story_decisions",{}).get(sid)
        if answer:
            decisions+=" · пользователь · "+answer["at"]+" · "+(answer["note"] or "разрешено начало работы")
        elif decisions!="Не указано":
            decisions+=" · нет отдельного подтверждения"
        checks=evidence.get((sid,"verify"),{}).get("result",{}).get("checks",[])
        proof=", ".join(f"{r.get('purpose')} exit={r.get('exit_code')}" for r in checks) or "Нет результатов"
        verdict=evidence.get((sid,"review"),{}).get("result",{}).get("verdict")
        if verdict:
            proof+=" · Review "+verdict
        lines.append("| "+" | ".join(str(x).replace("|",r"\|").replace("\n"," ") for x in
                                      (requirement,decisions,sid,tests,proof))+" |")
    return [*lines,""]
