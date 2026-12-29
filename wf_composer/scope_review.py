"""Decisions about additions to a task and early review of generated drafts."""
import json

from . import findings, review_findings
from .engine_storage import dump
from .model_context import Prompt, part


ENRICH_SCOPE = """Проверь происхождение требований. Обязательны исходное ТЗ, решения
владельца, утверждённые требования проекта и необходимые для корректности ограничения. Не выдавай
предложения агентов за разрешения. Для каждого спорного дополнения реши, оставить
его (keep) или исключить (drop), и объясни последствия. Если достаточно такого
выбора, дай pass. При потере требований или существенном противоречии дай reject.
Добавь в JSON поле scope. Для каждого дополнения укажи точный текст одной строки
из контекста вместе с маркером списка, решение keep или drop и причину. Пример
{"scope":[{"text":"- Добавить отчёт","decision":"drop","reason":"Нет требования"}]}.
Если все замечания полностью устраняются точным удалением указанных строк, передай scope_only=true
и pass. При иных замечаниях не ставь scope_only. Для самостоятельных замечаний заполни issues.
Если дополнений нет, верни пустой массив. Выбирай только самостоятельные пункты
верхнего уровня, начинающиеся с «- », «* » или «+ ». Не затрагивай строки ТЗ,
решения владельца, таблицы и заголовки.
Если дополнение нельзя выделить безопасно, запроси точечную правку через reject."""


DOCUMENTS = {"enrich":"context_pack.md", "architect":"architecture.md",
             "plan":"plan.md", "test_first":"test_design.md"}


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
    sources = [ctx.task["prompt"], ctx.item.get("owner_context", "")]
    phase = ctx.config["phases"]["enrich"]
    if phase["settings"]["use_kb"] and "rules" not in phase.get("input_exclusions",{}).get("executor",()):
        from .knowledge import current
        # The delivery mode and the fact that the model read a rule do not grant it authority.
        sources.extend(r["text"] for r in current(ctx)["rules"] if r.get("category") == "requirement"
                       and (r["mode"]=="always" or r["id"] in ctx.state.get("knowledge_reads",())))
    for answer in ctx.item.get("answers", {}).values():
        if answer.get("action") == "answer":
            sources.append(answer["args"]["answer"])
    if ctx.phase != "enrich":
        if ctx.story:
            sources.append(dump(ctx.story))
        for filename in ("context_pack.md", "architecture.md", "plan.md"):
            if DOCUMENTS[ctx.phase] != filename:
                sources.append(ctx.read(filename))
    protected = "\n".join(sources).casefold()
    positions = {}
    fenced = False
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        if not fenced and line.startswith(("- ", "* ", "+ ")) and line[2:].strip():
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
        # Only strip the source annotation Composer appends to a cited assertion.
        assertion = text[1:].strip()
        claim, marker, citation = assertion.rpartition("[kb:")
        if marker and "] (" in citation and " · `" in citation and citation.endswith("`)"):
            assertion = claim.strip()
        if assertion and assertion.casefold() in protected:
            continue
        i = positions[text][0]
        if i+1 < len(lines) and lines[i+1].strip() and lines[i+1][0].isspace():
            raise ValueError("Нельзя менять пункт с вложенным содержимым.")
        options.append(dict(text=text, reason=item["reason"], decision=item["decision"]))
    if not options:
        return
    mode = ctx.config["phases"]["enrich"]["settings"]["scope_decider"]
    if ctx.phase != "enrich" and ctx.config["phases"][ctx.phase]["gate"]["mode"] == "hybrid":
        mode = "human"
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
    filename = DOCUMENTS[ctx.phase]
    history = dict(decider=mode, items=options, attempt_id=ctx.item["id"], artifact=filename)
    if removed:
        if ctx.phase == "enrich":
            ctx.state["filtered_brief"] = ctx.item["id"]
        ctx.artifact(filename, revised)
        saved = ctx.read(filename).splitlines()
        dropped = [o for o in options if o["resolved"] == "drop"]
        retained = {line.strip() for line in saved}
        if saved != revised.splitlines() or any(o["text"] in retained for o in dropped):
            raise ValueError("Не удалось подтвердить точечное удаление пункта из " + filename)
        for option in dropped:
            if option["decision"] == "drop":
                findings.exact(ctx, option, filename)
        result["text"] = revised
        for entry in ctx.state["results"]:
            if entry["attempt_id"] == ctx.item["id"]:
                entry["result"] = result
        # An exact deletion confirms only an explicitly linked finding, never an unrelated one.
        if (len(options) == len(items) and verdict.get("scope_only") is True
                and not verdict.get("issues") and all(o["decision"] == o["resolved"] == "drop" for o in options)):
            verdict.update(findings=False, finding_kind="none", scope_confirmed=True)
        elif review_findings.blocks(verdict) and not verdict.get("issues"):
            history["needs_check"] = True
    name = "scope-decisions.json" if ctx.phase == "enrich" else ctx.phase + "-scope-decisions.json"
    ctx.artifact(name, json.dumps(history, ensure_ascii=False, indent=2))
    # The raw response stays in the call record. Its recommendations may have
    # been overruled, so do not feed them back to the next executor.
    verdict["scope"] = history
    ctx.item["scope_verdict"] = verdict
    ctx.checkpoint("scope_resolved", dict(decider=mode, kept=len(options)-len(removed), dropped=len(removed)))


def recheck(ctx, result, verdict):
    """For an ambiguous mixed verdict, verify the remaining objection on the revised text."""
    history = verdict.get("scope")
    if "scope_verdict" not in ctx.item or not isinstance(history, dict):
        return verdict
    if history.get("needs_check") and "scope_recheck" not in ctx.item:
        focus = ("Проверь только оставшиеся замечания после удаления пунктов. "
                 "Если они устранены, верни pass и findings=false. Если остались, верни reject "
                 "с конкретным основанием. Новые правки scope не предлагай.")
        data = {"text":result["text"], "feedback":verdict.get("feedback"), "edits":history["items"]}
        fresh = review_findings.checked(ctx, data, "judge", stage="scope_check", focus=focus, require_clear=True)
        ctx.item["scope_recheck"] = dict(fresh, scope=history)
    # Keep the original edits for the judge and the audit artifact. Later agents
    # need the verdict on the accepted document, without reintroducing dropped text.
    final = ctx.item["scope_recheck"] if history.get("needs_check") else verdict
    decisions = [{k: item[k] for k in ("resolved", "finding_id") if k in item}
                 for item in history["items"]]
    return dict(final, scope=dict(decider=history["decider"], artifact=history["artifact"], items=decisions))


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
        if attempt:
            findings.revised(ctx, stage, iteration=attempt)
        verdict = review_findings.checked(ctx, result, "judge", stage=stage, focus=focus)
        findings.review(ctx, stage, "judge", verdict, iteration=attempt)
        if verdict["verdict"] == "pass":
            if graph and verdict.get("findings") and verdict.get("feedback"):
                ctx.item["graph_advice"] = verdict["feedback"]
            # Keep editorial advice in the review log without requiring a manual
            # hierarchy decision when the factory owns automatic decomposition.
            automatic = ctx.state.get("factory", {}).get("auto_slice")
            if (not graph and verdict.get("findings") and verdict.get("feedback")
                    and (not automatic or review_findings.blocks(verdict))):
                ctx.item["hierarchy_advice"] = str(verdict["feedback"])
            return draft
        reason = verdict.get("feedback") or "Требуется уточнение объёма работы."
        if left == 0:
            answer = ctx.ask("scope_limit", "Судья отклонил карту тестов." if graph else
                             "Судья отклонил разбиение на Story.", ["extend", "accept"],
                             {"text":text, "feedback":reason, "default_attempts":max(1,gate["max_retries"])})
            if answer["action"] == "accept":
                findings.waive(ctx, stage)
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
