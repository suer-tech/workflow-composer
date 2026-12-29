"""Request evidence for a repeated return. The model alone evaluates it and chooses the route."""

import json

from .model_context import part
from .text_formats import handoff

JUDGE = (
    "При повторном возврате проверь обоснование выбора фазы отдельно от наличия дефекта. "
    "Сопоставь предыдущие попытки с исходным инцидентом. Проверь, какое допущение пересмотрено, "
    "почему отклонена альтернатива и как следующий шаг отличит верную гипотезу от ошибочной. "
    "Если предложение повторяет опровергнутый подход без новых оснований, верни решение автору "
    "на пересмотр. Наличие заполненных полей само по себе ничего не доказывает. "
    "Перед принятием результата после нескольких возвратов объясни, что подтверждает устранение "
    "общей причины за пределами известных примеров и почему остаточный риск приемлем."
)


def _rejections(ctx):
    """Task-wide gates revisit their own output. Story decisions can span phases."""
    return [
        row
        for row in ctx.state.get("results", ())
        if row.get("story_id") == ctx.sid
        and (ctx.sid is not None or row.get("phase") == ctx.phase)
        and row.get("outcome") == "rejected"
        and row.get("attempt_id")
    ]


def previous(ctx):
    return [row["attempt_id"] for row in _rejections(ctx)]


def needs_history(ctx, *, passed):
    """Only controls the documentation requirement. It never selects a destination."""
    return len(previous(ctx)) >= (2 if passed else 1)


def references(ctx, answer):
    """Preserve the last link for older readers and validate every cited journal ID."""
    prior = previous(ctx)
    if not prior:
        return {}
    latest = prior[-1]
    ids = answer.get("reviewed_attempts", [answer.get("reviewed_attempt")])
    if (not isinstance(ids, list) or not all(isinstance(i, str) and i in prior for i in ids)
            or latest not in ids or answer.get("reviewed_attempt", latest) != latest
            or len(set(ids)) != len(ids) or len(ids) < min(2, len(prior))):
        return {}
    return {"reviewed_attempt": latest, "reviewed_attempts": ids}


def instructions(choices, *, reviewer=False):
    from .causal_analysis import SCOPE

    options = [
        (
            "Перед повторным возвратом остановись и заново исследуй причину. Сверь исходные факты "
            "с текущим поведением. Проверь, где именно возникло отклонение, и какое предположение "
            "прошлых попыток могло быть неверным. Различай ошибку диагноза, ошибку подхода и отдельный "
            "дефект реализации. Оцени, относится ли оставшийся риск к критериям приёмки. "
            "При переходе вперёд после нескольких возвратов объясни, чем подтверждено устранение "
            "общей причины и почему остаточный риск допустим. Успех на накопленных примерах "
            "сам по себе не доказывает выполнение общего требования. "
            + ("" if reviewer else SCOPE)
        )
    ]
    if "enrich" in choices:
        options.append(
            "Если спорны исходные факты или диагноз, рассмотри Enrich для повторного исследования."
        )
    if "architect" in choices:
        options.append(
            "Если причина подтверждена, но способ решения воспроизводит дефект, рассмотри Architect, "
            "даже если его пропустили в начале. Сравни способы устранения общей причины."
        )
    if "build" in choices:
        options.append(
            "Для повторного Build объясни, что изменит результат именно теперь. Ещё один пример "
            "или исключение без новой гипотезы не обосновывает очередную попытку."
        )
    options.append(
        "В обосновании сопоставь попытки, проверь диагноз, объясни выбор между маршрутами "
        "и укажи следующий шаг с ожидаемым результатом. Для независимого дефекта объясни отличие."
    )
    return part("Обоснование перехода", "Composer", " ".join(options))


def reference(ctx):
    rows = _rejections(ctx)
    # Keep the index useful even when feedback is excluded. No reports or logs here.
    index = [{"id": row["attempt_id"], "phase": row.get("phase"),
              "route": ((row.get("result") or {}).get("decision") or {}).get("route")} for row in rows]
    link = ("Добавь в служебный JSON поле reviewed_attempt с указанным ID. " if len(rows) == 1 else
            "В служебном JSON укажи reviewed_attempts — массив ID последней и хотя бы одной более "
            "ранней отклонённой попытки из списка. Сопоставь их результаты в обосновании. ")
    return (
        "Отклонённые попытки · " + json.dumps(index, ensure_ascii=False) + "\n"
        "Проверяемая попытка · " + rows[-1]["attempt_id"] + "\n"
        "При повторном возврате и при принятии после нескольких отклонений обоснование и ссылки "
        "обязательны. " + link +
        "Сверь замечания, исправления и замеры в доступном журнале. Объясни, что пробовали, "
        "что изменилось и почему это новый дефект или повтор. При повторе одного класса дефектов "
        "перепроверь первопричину по первому расхождению с ожидаемым поведением. Назови факт, "
        "который подтверждает или опровергает прежний диагноз. При принятии исправления укажи доказательство "
        "устранения общей причины, выполнение критериев, регрессии и приемлемость оставшихся рисков. "
        "При возврате сравни альтернативы и укажи проверяемый следующий шаг. Если подтверждаешь "
        "предложенный возврат, обоснуй маршрут, не объявляй дефект устранённым."
    )


def clarification(ctx, choices, *, reviewer=False, gate=False):
    """Check explicit references and presence of a report. Only models assess its meaning."""
    prior = previous(ctx)
    if not prior:
        return {}
    field = "feedback" if reviewer else "reason"
    attempt = prior[-1]

    def missing(raw):
        answer = handoff(raw, field) or {}
        route = answer.get("route")
        passed = (
            answer.get("verdict") == "pass"
            if reviewer
            else route in ("approve", "review")
        )
        if not needs_history(ctx, passed=passed):
            return ""
        if not reviewer and route == "human" and route in choices:
            return ""
        if reviewer and answer.get("verdict") not in ("pass", "reject"):
            return ""
        if (
            not passed
            and not gate
            and (
                not isinstance(route, str)
                or route not in choices
                or (reviewer and route == "approve")
            )
        ):
            detail = (
                "Укажи route из списка "
                + ", ".join(k for k in choices if k != "approve")
                + ". "
            )
        elif not isinstance(answer.get(field), str) or not answer[field].strip():
            detail = "Отсутствует " + field + ". "
        elif not references(ctx, answer):
            detail = "Проверь ссылки на рассмотренные попытки. "
        else:
            return ""
        return (
            "Уточни обоснование перехода. "
            + detail
            + reference(ctx)
            + " Используй уже собранные материалы без повтора проверок. Можешь пересмотреть решение. "
            "Верни полный исправленный ответ с исходными обязательными полями."
        )

    return {"clarify": missing, "attempt_ref": attempt}


def explanation(answer, field="reason"):
    value = answer.get(field)
    if not isinstance(value, str) or not value.strip():
        return ""
    return value.strip()
