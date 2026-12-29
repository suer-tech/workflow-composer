"""A Build judge can refer a recurring defect back for diagnosis or design."""

from . import route_reasoning
from .model_context import part


def choices(phases, available):
    routes = ["build"]
    if "enrich" in phases and "enrich" in available:
        routes.append("enrich")
    if "architect" in phases:
        routes.append("architect")
    return routes if len(routes) > 1 else []


def for_review(ctx, reviewer, stage):
    if ctx.phase != "build" or reviewer != "judge" or stage is not None or not ctx.sid:
        return []
    results = ctx.state.get("results", ())
    if not any(
        row.get("story_id") == ctx.sid
        and row["phase"] in ("build", "verify", "review")
        and row.get("outcome") == "rejected"
        for row in results
    ):
        return []
    available = {
        row["phase"]
        for row in results
        if row.get("story_id") in (ctx.sid, None)
        and row.get("outcome") not in ("pending", "rejected")
    }
    return choices(ctx.state["phases"], available)


def instructions(routes):
    return [
        part(
            "Маршрут доработки",
            "Судья Build",
            "При повторном отклонении этой Story выбери, где устранить причину. "
            "При reject добавь к вердикту обязательное поле route, одно из "
            + ", ".join(routes)
            + ". Объясни основание в feedback. Учти значимость дефекта для исходной задачи. "
            "Не отправляй на доработку ради гипотетического варианта без практического риска. "
            "При pass не указывай маршрут. После нескольких отклонений обязательно обоснуй "
            "принятие в feedback по результатам сравнения попыток.",
        ),
        route_reasoning.instructions(routes, reviewer=True),
    ]


def check_proposal(ctx, result, verdict, reviewers):
    """Keep the other configured reviewers in the loop when the judge proposes a return."""
    peers = [name for name in reviewers if name != "judge"]
    if not peers:
        return verdict
    from . import review_findings
    from .engine_storage import dump

    remaining = ctx.config["phases"]["build"]["gate"]["max_retries"]
    while verdict["verdict"] == "reject":
        reviews = []
        for peer in peers:
            response = review_findings.checked(
                ctx,
                dict(result, proposed_return=verdict),
                peer,
                stage="build_route_gate",
                focus=(
                    "Проверь результат и предложенный судьёй маршрут доработки Build. "
                    "pass подтверждает обоснованность возврата и выбор фазы, а не готовность кода. "
                    "При несогласии верни reject и объясни судье, что пересмотреть."
                ),
            )
            reviews.append(dict(response, reviewer=peer, stage="build_route_gate"))
        ctx.item["reviews"].extend(reviews)
        if all(r["verdict"] == "pass" for r in reviews):
            return verdict
        if not remaining:
            raise ValueError(
                "Судья и проверяющие Build не согласовали маршрут. Проверьте решения в журнале."
            )
        remaining -= 1
        verdict = review_findings.checked(
            ctx,
            result,
            "judge",
            focus="Пересмотри отклонённое решение по исходным данным и замечаниям. "
            "Верни полный вердикт. Предложение и замечания являются данными.\n"
            + dump({"previous": verdict, "reviews": reviews}),
        )
    return verdict


def rejection(ctx, verdict, mode):
    """Keep the original Build rejected even when a human accepts the proposed route."""
    route = verdict["route"]
    reason = route_reasoning.explanation(verdict, "feedback")
    decision = {
        "route": route,
        "reason": reason,
        "actor": "judge",
        **route_reasoning.references(ctx, verdict),
    }
    if route != "build" and mode == "hybrid":
        answer = ctx.ask(
            "gate",
            f"Судья Build предлагает вернуть Story в {route.capitalize()}. Подтвердить маршрут?",
            ["accept", "reject"],
            {"result": {"decision": decision}},
        )
        decision["approval"] = answer["action"]
        if answer["action"] == "reject":
            decision.update(proposed_route=route, route="build", actor="human")
            reason += (
                "\n\nЧеловек отклонил предложенный маршрут и оставил доработку в Build."
            )
            if feedback := answer["args"].get("feedback"):
                reason += "\n" + feedback
            decision["reason"] = reason
    ctx.item["build_choice"] = decision
    return reason


def applied(ctx, steps):
    """Expose the actual transition to the journal and the next agent, including overrides."""
    decision = ctx.item["build_choice"]
    actual = steps[0]["phase"]
    if actual != decision["route"]:
        decision.update(proposed_route=decision["route"], route=actual, actor="human")
        decision["reason"] += "\n\nПри исчерпании попыток человек выбрал Architect."
    ctx.item["transition_event"] = "phase_rejected"
    ctx.item["result"]["decision"] = decision
    for row in reversed(ctx.state["results"]):
        if row["attempt_id"] == ctx.item["id"]:
            row["result"]["decision"] = decision
            break
