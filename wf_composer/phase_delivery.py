"""Publish a run's measured results and deliver an accepted Build."""
import json

from .analytics import AnalyticsService
from .git_ops import finish_delivery, valid_subject


def _cell(value):
    return str(value).replace("|", r"\|").replace("\n", " ").replace("\r", "")


def _cost(row):
    cost = row["known_cost_usd"]
    return cost if row["cost_complete"] else f"{cost} (частичный итог)"


def _count(row, direction):
    unknown = row[f"unknown_{direction}_calls"]
    known = row[f"{direction}_tokens"]
    return f"{known} (+ {unknown} неизвестн.)" if unknown else known


def report(ctx):
    """Write the same run artifact before approval and again after delivery."""
    usage = AnalyticsService(ctx.engine.store)
    task_id = ctx.task["id"]
    delivery = ctx.state.get("delivery", {})
    lines = [f"# Отчёт по задаче {_cell(task_id)}", "", f"Запуск `{ctx.run_id}`", "",
             "## Исполнение", ""]
    if policy:=ctx.state.get("factory"):
        lines.extend([f"Карта v{policy.get('version')} · Intake №{policy.get('revision')} · {policy.get('automation','manual')}",
                      f"База `{ctx.task.get('base_sha') or '—'}` · дерево `{(ctx.state.get('snapshot') or {}).get('tree','—')}`",""])
        for f in ctx.state.get("prior_fixes",[]):
            lines.append(f"- Предыдущая задача {_cell(f['task_id'])} · `{f['sha']}`")
    if ctx.state.get("routing"):
        from .factory_route import describe
        lines.extend(["## Выбор маршрута", "", describe(ctx.state["routing"]), ""])
    from . import findings
    lines.extend(findings.report(ctx.state))
    from .attempts import current_outputs, traceability
    lines.extend(traceability(ctx.state))
    outputs = current_outputs(ctx.state)
    for row in outputs:
        phase = row["phase"]
        story = row.get("story_id") or "общая фаза"
        result = row.get("result")
        if phase == "review" and isinstance(result, dict) and result.get("scope") == "project":
            verdict = "Есть замечания" if result["defect"] else "Замечаний нет"
            lines.extend(["### Review · Ревью проекта", "", f"**{verdict}**", ""])
            if result.get("revision"):
                lines.extend(["#### Уточнённое заключение", "", result["revision"]["feedback"], ""])
                continue
            for judgment in result["judgments"]:
                title = "Замечания" if judgment["verdict"] == "reject" else "Пройдено"
                lines.extend([f"#### {_cell(judgment['role'])} · {title}", ""])
                feedback = judgment.get("feedback")
                if feedback:
                    lines.extend([feedback, ""])
            continue
        lines.extend([f"### {_cell(phase)} · {_cell(story)}", ""])
        for review in row.get("reviews", []):
            if review.get("stage") == "ocr_gate":
                label = "Судья" if review["reviewer"] == "judge" else review["reviewer"]
                lines.append(f"- Диагностика OCR · {_cell(label)} · {review['verdict']} — {_cell(review['feedback'])}")
        if isinstance(result, dict):
            if result.get("analysis"):
                lines.extend([result["analysis"], ""])
            for key, label in (("coverage", "Покрытие"), ("metrics", "Метрики")):
                for name, value in (result.get(key) or {}).items():
                    unit = "%" if key == "coverage" else ""
                    lines.append(f"- {label} · {_cell(name)} — {_cell(value)}{unit}")
            for check in result.get("checks", []):
                command = json.dumps(check.get("argv"), ensure_ascii=False)
                lines.append(f"- {_cell(check.get('purpose', 'Команда'))} · {_cell(command)} · exit={check.get('exit_code')}")
                if check.get("reused_from"):
                    lines.append(f"  Результат из журнала Verify · {_cell(check['reused_from'])}")
                if check.get("detected"):
                    lines.append(f"  Автоподбор · {_cell(check['cwd'])} · {_cell(check['detected'])}")
                if check.get("error"):
                    lines.append(f"  Ошибка · {_cell(check['error'])}")
            if result.get("text"):
                lines.extend([str(result["text"]), ""])
            for key, value in result.items():
                if key not in {"coverage", "metrics", "checks", "text", "analysis"} and value not in (None, "", []):
                    lines.append(f"- {_cell(key)} — {_cell(json.dumps(value, ensure_ascii=False))}")
        elif result:
            lines.append(str(result))
        lines.append("")
    if len(outputs) < len(ctx.state.get("results", [])):
        lines.extend(["## История попыток", ""])
        for i, attempt in enumerate(ctx.state["results"], 1):
            status = "актуальная" if any(attempt is x for x in outputs) else "архив"
            lines.append(f"- {i}. {_cell(attempt['phase'])} · {status} · " + _cell(attempt.get("attempt_id", "")))
            if status == "архив" and attempt["phase"]=="verify":
                for check in attempt["result"].get("checks",[]):
                    lines.append(f"  - {_cell(check.get('purpose'))} · exit={check.get('exit_code')}")
        lines.append("")
    lines.extend(["## Использование моделей", ""])
    for group, label in (("phase", "Фаза"), ("agent", "Роль")):
        summary = usage.summary(run_id=ctx.run_id, group_by=group)
        lines.extend([f"| {label} | Вызовы | Ввод | Вывод | Известная стоимость, USD |",
                      "| --- | ---: | ---: | ---: | ---: |"])
        for row in [*summary["groups"], dict(summary["total"], key="Итого")]:
            lines.append(f"| {_cell(row['key'])} | {row['calls']} | {_count(row, 'input')} | "
                         f"{_count(row, 'output')} | {_cost(row)} |")
        lines.append("")
    if delivery:
        lines.extend(["## Доставка", "", f"Исход · {_cell(delivery['status'])}"])
        if delivery.get("commit"):
            lines.append(f"Коммит · `{delivery['commit']}`")
        if delivery.get("message"):
            lines.append(f"Сообщение · {_cell(delivery['message'])}")
        if delivery.get("merged"):
            lines.append("Изменения слиты в базовую ветку.")
    markdown = "\n".join(lines).rstrip() + "\n"
    ctx.artifact("summary_report.md", markdown)
    return markdown


def commit_prompt(changes):
    return ("Write one Conventional Commits subject line for the accepted work. "
            "Use type(optional-scope): description. No commentary or Markdown.\n"
            "Changed files: " + changes)


def finish(ctx):
    """Called after the final acceptance decision (or the final enabled phase)."""
    state = ctx.state
    build = ctx.config["phases"]["build"]["enabled"]
    enabled = ctx.config["completion"]["auto_commit"] and build
    if not enabled:
        state["delivery"] = dict(status="disabled", commit=None, merged=False)
    elif not state.get("delivery"):
        if not state.get("snapshot"):
            raise ValueError("Нет проверенного снимка файлов. Запустите задачу заново.")
        changes = [r["result"].get("changed_paths", []) for r in state.get("results", [])
                   if r["phase"] == "build" and isinstance(r.get("result"), dict)]
        message = state.get("commit_message")
        if not message:
            message = ctx.call(commit_prompt(json.dumps(changes, ensure_ascii=False))).strip()
            if not valid_subject(message):
                raise ValueError("Codex returned an invalid Conventional Commit subject")
            state["commit_message"] = message
            ctx.checkpoint()
        result = finish_delivery(ctx.engine.store, ctx.task["id"], success=True, auto_commit=True,
                                 merge=False, message=message, run_id=ctx.run_id,
                                 expected_snapshot=state["snapshot"])
        if result["status"] == "no_worktree":
            raise ValueError("Missing task worktree for accepted Build")
        state["delivery"] = dict(result, message=message)
        ctx.checkpoint()
    delivery = state["delivery"]
    if enabled and state.get("merge") and not state.get("merge_checked"):
        # A recorded commit is validated against the worktree on repeated calls.
        if delivery["commit"]:
            merged = finish_delivery(ctx.engine.store, ctx.task["id"], success=True, auto_commit=True,
                                     merge=True, message=delivery["message"], run_id=ctx.run_id,
                                     strict_base=bool(state.get("factory")),
                                     expected_snapshot=state["snapshot"])
            delivery["merged"] = merged["merged"]
        state["merge_checked"] = True
        ctx.checkpoint()
    report(ctx)
    return delivery

