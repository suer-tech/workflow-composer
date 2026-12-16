"""Decisions about additions to a task and early review of generated drafts."""
import json
import re

from .engine_storage import dump
from .model_context import Prompt, part


ENRICH_SCOPE = """Проверь происхождение требований. Обязательны исходное ТЗ, решения
владельца, правила проекта и необходимые для корректности ограничения. Не выдавай
предложения агентов за разрешения. Для каждого спорного дополнения реши, оставить
его (keep) или исключить (drop), и объясни последствия. Если достаточно такого
выбора, дай pass. При потере требований или существенном противоречии дай reject.
Добавь в JSON поле scope. Для каждого дополнения укажи точный текст одной строки
из контекста вместе с маркером списка, решение keep или drop и причину. Пример
{"scope":[{"text":"- Добавить отчёт","decision":"drop","reason":"Нет требования"}]}.
Если дополнений нет, верни пустой массив. Выбирай только самостоятельные пункты
верхнего уровня, начинающиеся с «- », «* » или «+ ». Не затрагивай строки ТЗ,
решения владельца, таблицы и заголовки.
Если дополнение нельзя выделить безопасно, запроси точечную правку через reject."""


def enabled(ctx):
    if not getattr(ctx, "state", {}).get("scope_review"):
        return False
    gate = ctx.config["phases"][ctx.phase].get("gate", {})
    return gate.get("mode") in ("agent", "hybrid") and "judge" in gate["reviewers"]


def resolve_requirements(ctx, result, verdict):
    """Only apply exact, unambiguous list edits to the generated context, once."""
    items = verdict.get("scope", [])
    if not isinstance(items, list):
        raise ValueError("Ожидался список спорных требований scope.")
    if not items:
        return
    lines = result["text"].splitlines(keepends=True)
    from .phase_content import architecture_rules
    sources = [ctx.task["prompt"], ctx.item.get("owner_context", "")]
    if ctx.config["phases"]["enrich"]["settings"]["use_kb"]:
        sources.append(architecture_rules(ctx))
    for answer in ctx.item.get("answers", {}).values():
        if answer.get("action") == "answer":
            sources.append(answer["args"]["answer"])
    protected = "\n".join(sources).casefold()
    positions = {}
    fenced = False
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        if not fenced and re.match(r"^[-*+] +\S", line):
            positions.setdefault(line.strip(), []).append(i)
    seen = set()
    options = []
    for item in items:
        if (not isinstance(item, dict) or item.get("decision") not in ("keep", "drop")
                or not all(isinstance(item.get(k), str) and item[k].strip() for k in ("text","reason"))):
            raise ValueError("Судья должен указать пункт, решение keep/drop и основание.")
        text = item["text"].strip()
        if len(positions.get(text, [])) != 1 or text in seen:
            raise ValueError("Спорный пункт должен точно соответствовать одной строке списка.")
        seen.add(text)
        if text[1:].strip().casefold() in protected:
            continue
        i = positions[text][0]
        if i+1 < len(lines) and lines[i+1].strip() and lines[i+1][0].isspace():
            raise ValueError("Нельзя менять пункт с вложенным содержимым.")
        options.append(dict(text=text, reason=item["reason"], decision=item["decision"]))
    if not options:
        return
    mode = ctx.config["phases"]["enrich"]["settings"]["scope_decider"]
    choices = [o["decision"] for o in options]
    if mode == "human":
        answer = ctx.ask("scope_choices", "Какие дополнения к ТЗ оставить?", ["resolve_scope"],
                         {"items": options, "text": result["text"]})
        choices = answer["args"]["choices"]
    removed = set()
    for option, choice in zip(options, choices, strict=True):
        option["resolved"] = choice
        if choice == "drop":
            text = option["text"]
            removed.add(positions[text][0])
    revised = "".join(line for i, line in enumerate(lines) if i not in removed)
    if not revised.strip():
        raise ValueError("Нельзя удалить весь контекст.")
    history = dict(decider=mode, items=options, attempt_id=ctx.item["id"])
    ctx.artifact("scope-decisions.json", json.dumps(history, ensure_ascii=False, indent=2))
    if removed:
        ctx.state["filtered_brief"] = ctx.item["id"]
        ctx.artifact("context_pack.md", revised)
        result["text"] = revised
        # After a checkpoint the two dictionaries need not share an identity.
        for entry in ctx.state["results"]:
            if entry["attempt_id"] == ctx.item["id"]:
                entry["result"] = result
    # The raw response stays in the call record. Its recommendations may have
    # been overruled, so do not feed them back to the next executor.
    verdict["scope"] = history
    ctx.item["scope_verdict"] = verdict
    ctx.checkpoint("scope_resolved", dict(decider=mode, kept=len(options)-len(removed), dropped=len(removed)))


def review_draft(ctx, draft, *, stage, parse):
    """Use the attempt's normal call cache for replay after a pause or restart."""
    if not enabled(ctx):
        return draft
    graph = stage == "scope_graph"
    focus = ("Оцени только карту ветвлений до записи тестов. Проверь границы Story, пропущенные "
             "исходы и дубли. Исходники тестов и результаты исполнения появятся позже." if graph else
             "Оцени только предложенную иерархию по принятому плану. Проверь охват ТЗ, "
             "лишние и чрезмерно крупные Story, зависимости и самостоятельность результатов.")
    plan = ctx.read("plan.md") if not graph else ""
    gate = ctx.config["phases"][ctx.phase]["gate"]
    left = gate["max_retries"]
    attempt = 0
    while True:
        text = draft if graph else dump(draft)
        result = {"draft": text}
        if plan:
            result["plan.md"] = plan
        verdict = ctx.engine._review_output(ctx, result, "judge", stage=stage, focus=focus)
        if verdict["verdict"] == "pass":
            if graph and verdict.get("findings") and verdict.get("feedback"):
                ctx.item["graph_advice"] = verdict["feedback"]
            if not graph and verdict.get("findings") and verdict.get("feedback"):
                ctx.item["hierarchy_advice"] = str(verdict["feedback"])
            return draft
        reason = verdict.get("feedback") or "Требуется уточнение объёма работы."
        if left == 0:
            answer = ctx.ask("scope_limit", "Судья отклонил карту тестов." if graph else
                             "Судья отклонил разбиение на Story.", ["extend", "accept"],
                             {"text":text, "feedback":reason, "default_attempts":max(1,gate["max_retries"])})
            if answer["action"] == "accept":
                return draft
            left = answer["args"].get("attempts", max(1, gate["max_retries"]))
        left -= 1
        attempt += 1
        contract = ("Return only the updated Mermaid flowchart. Do not write tests." if graph else
                    "Return the entire updated JSON array of Epics with stories, id, title, description, "
                    "depends_on and requires_approval. Preserve unaffected IDs and dependencies.")
        prompt = Prompt([part("Доработка предложения", ctx.phase,
                              f"Revise only the draft using the review. Revision {attempt}. " + contract),
                         part("Принятый план", "Plan", plan),
                         part("Предложение", ctx.phase, text),
                         part("Основание доработки", "Судья", reason)])
        draft = parse(ctx.call(prompt, stage="cfg" if graph else "decomposition"))
