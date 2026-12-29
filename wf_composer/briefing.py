"""Bounded panel interview. Stable IDs are local to the task's briefing."""
import json
from difflib import SequenceMatcher
from .text_formats import numbered_line, json_body

FOLLOW_UP = (
    "Assess all edge cases supported by the incident, approved requirements or proven regressions "
    "against the answers. Do not invent scenarios or repeat earlier questions. Return ONLY a JSON array "
    "of new, essential unresolved questions. Return [] when there are none.\n"
)


def _object(raw):
    try:
        result = json.loads(json_body(raw))
        return result if isinstance(result, dict) else {}
    except ValueError:
        return {}


def _batches(ids, positions):
    batch, size = [], 0
    for key in ids:
        amount = sum(len(str(p.get(key, ""))) for p in positions.values())
        if batch and size + amount > 64000:
            yield batch
            batch, size = [], 0
        batch.append(key)
        size += amount
    if batch:
        yield batch


def _positions(raw, agenda):
    values = _object(raw)
    if values:
        return {k:v.strip() for k,v in values.items() if k in agenda and isinstance(v,str) and v.strip()}
    if len(agenda) == 1 and not raw.lstrip().startswith(("{", "[")):
        return {next(iter(agenda)):raw.strip()}
    # Compatibility with older saved panel responses that use a numbered list.
    blocks = []
    for line in raw.splitlines():
        index, body = numbered_line(line)
        if index:
            if index != str(len(blocks) + 1):
                return {}
            blocks.append([body])
        elif blocks:
            blocks[-1].append(body)
    if len(blocks) != len(agenda):
        return {}
    return {key:"\n".join(lines).strip() for key, lines in zip(agenda, blocks)}


def panel(ctx, settings, source, first, deep):
    from .phase_content import enrichment_request, _questions
    limit = ctx.state["brief_policy"]["questions"]
    questions = first
    seen, entries, transcript = {}, [], []
    def checkpoint():
        ctx.data["interview"] = entries
        ctx.checkpoint()
    def ask(prompt, stage):
        return ctx.call(enrichment_request(ctx, prompt), stage=stage)
    def unique(values):
        for text in values:
            key = " ".join(text.casefold().split())
            if key in seen:
                continue
            similar = [k for q,k in seen.items() if SequenceMatcher(None,q[:500],key[:500]).ratio()>=0.82]
            qid = f"Q{len(seen)+1:03}"
            seen[key]=qid
            yield {"id":qid,"question":text,"related":similar,"source":"briefing","status":"open"}
    pending = list(unique(questions))
    for number in range(1,ctx.state["brief_policy"]["rounds"]+1):
        if not pending:
            break
        if number>1:
            choice=ctx.ask("brief_round",f"Готово раундов: {number-1}. Осталось вопросов: {len(pending)}. Продолжить?",
                           ["finish_brief","more_questions"],
                           {"text":"\n".join(q["id"]+" · "+q["question"] for q in pending),"rounds":number-1})
            if choice["action"]!="more_questions":
                break
        current, pending = pending[:limit], pending[limit:]
        entries.extend(current)
        agenda = {v["id"]:v["question"] for v in current}
        checkpoint()
        roles = {}
        for role in ("product owner","engineer","tester"):
            raw = ask(f"Answer each interview question independently as the {role} on an AI panel. "
                      "Return JSON mapping question IDs to concise answers. Mark assumptions and disagreements.\n"
                      +source+"\nPrior answers:\n"+"\n".join(transcript)+"\nQuestions:\n"+json.dumps(agenda,ensure_ascii=False),
                      "panel_"+role.replace(" ","_"))
            positions = _positions(raw, agenda)
            missing = [k for k in agenda if not positions.get(k)]
            if missing:
                more = ask(f"As {role}, return only missing answers as a JSON object keyed by ID.\n"+source+
                           "\n"+json.dumps({k:agenda[k] for k in missing},ensure_ascii=False),"panel_"+role.replace(" ","_"))
                positions.update(_positions(more, missing))
            roles[role] = positions
            for q in current:
                q.setdefault("opinions",{})[role] = positions.get(q["id"],"")
            checkpoint()
        answers={}
        for batch in _batches(agenda,roles):
            missing=batch
            for attempt in range(2):
                payload={k:dict(question=agenda[k],opinions={r:v.get(k) for r,v in roles.items()}) for k in missing}
                ctx.item["summary_ids"]=missing
                raw=ask("Synthesize the panel's responses to each question. No tools. Preserve disagreements. "
                        "A panel assumption is never owner approval. Return ONLY JSON keyed by ID, each value "
                        'an object with answer (text) and status (resolved, assumption or open).\n'+
                        json.dumps(payload,ensure_ascii=False),"synthesis")
                response=_object(raw)
                if len(missing)==1 and not response and raw.strip() and not raw.lstrip().startswith("{"):
                    response={missing[0]:raw}
                for key in missing:
                    val=response.get(key)
                    if isinstance(val,str):
                        val={"answer":val,"status":"assumption"}
                    if isinstance(val,dict) and isinstance(val.get("answer"),str) and val["answer"].strip():
                        answers[key]=val
                missing=[k for k in missing if k not in answers]
                if not missing:
                    break
            for q in current:
                if q["id"] not in batch:
                    continue
                val=answers.get(q["id"],{})
                status=val.get("status")
                if status in ("resolved","assumption") and all(q["opinions"].values()):
                    q["status"]=status
                q["answer"]=val.get("answer","No consensus. Owner decision required.")
                transcript.append(f"### {q['id']} · {q['question']}\n\n[{q['status']}] {q['answer']}")
            checkpoint()
        ctx.item.pop("summary_ids",None)
        if deep and not pending and number < ctx.state["brief_policy"]["rounds"]:
            raw=ask(FOLLOW_UP+source+"\n"+"\n".join(transcript),
                    "briefing")
            pending=list(unique(_questions(raw)))
    if pending:
        entries.extend(pending)
        transcript.append("## Open questions for the task owner (not approved)\n\n"+
                          "\n".join("- "+q["id"]+" · "+q["question"] for q in pending))
    ctx.artifact("questions.json",json.dumps(entries,ensure_ascii=False,indent=2))
    return "# Brief\n\n"+source+"\n\n"+"\n\n".join(transcript)
