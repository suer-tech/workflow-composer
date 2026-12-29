"""Structured review findings. Never infer severity from natural language."""
import json

from .causal_analysis import SCOPE

GUIDE = (
    "При findings=true добавь finding_kind. Укажи editorial только при pass и исключительно "
    "редакторских советах по форме или повторам. Любой нерешённый вопрос по фактам, требованиям, "
    "объёму, рискам или доказательствам, в том числе вместе с советом, требует substantive. "
    "При отсутствии замечаний верни findings=false. Для нескольких замечаний добавь issues "
    "со списком отдельных строк, по одной на каждый независимый вопрос. "
    "Если нужна смысловая доработка, верни reject. Для исправленной версии проверь прежние замечания. "
    + SCOPE
)


def details(review):
    """Retain the complete actionable list when the model gives only a summary in feedback."""
    issues = review.get("issues")
    if isinstance(issues, list) and issues and all(isinstance(s, str) and s.strip() for s in issues):
        feedback = str(review.get("feedback") or "")
        for issue in dict.fromkeys(s.strip() for s in issues):
            if issue not in feedback:
                feedback += "\n- " + issue
        review.update(feedback=feedback.strip(), findings=True)
    return review


def kind(review):
    """Treat legacy, mixed and malformed findings conservatively."""
    category = review.get("finding_kind")
    if review.get("verdict", review.get("review")) != "pass":
        return "substantive"
    if category == "editorial" and review.get("findings") is True and str(review.get("feedback") or "").strip():
        return "editorial"
    if review.get("findings", False) is False and category in (None, "none"):
        return "none"
    return "substantive"


def blocks(review):
    return kind(review) == "substantive"


def checked(ctx, result, reviewer, *, stage=None, focus=None, require_clear=False):
    """Ask the same reviewer to resolve a contradiction before applying any edits."""
    verdict = ctx.engine._review_output(ctx, result, reviewer, stage=stage, focus=focus)
    if verdict["verdict"] != "pass" or not blocks(verdict):
        return verdict
    # A pass with proposed scope edits is valid until the exact edits have been
    # applied. Their subsequent recheck requires a clear answer on what remains.
    if not require_clear and not (verdict.get("finding_kind") == "substantive" and verdict.get("issues")):
        return verdict
    clarification = (
        "Уточни свой вердикт. Ты указал pass вместе с нерешёнными замечаниями. "
        "Повторно сопоставь их с представленным результатом. Если требуется доработка, "
        "верни reject и перечисли оставшиеся проблемы. Если результат принят, объясни почему "
        "и верни pass с findings=false либо только с редакторскими рекомендациями "
        "finding_kind=editorial. Сохрани остальные обязательные поля ответа. "
        "Предыдущее заключение приведено как данные для проверки.\n"
        + json.dumps(verdict, ensure_ascii=False)
    )
    if focus:
        clarification = focus + "\n" + clarification
    final = ctx.engine._review_output(ctx, result, reviewer, stage=stage, focus=clarification)
    if final["verdict"] == "pass" and blocks(final):
        raise ValueError(
            f"Проверяющий {reviewer} повторно указал pass при нерешённых замечаниях. "
            "Решение не принято. Проверьте ответ в журнале и повторите уточнение."
        )
    return final
