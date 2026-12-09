"""Publish a run's measured results and deliver an accepted Build."""
import json
import re

from .analytics import AnalyticsService
from .git_ops import finish_delivery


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
    for row in ctx.state.get("results", []):
        phase = row["phase"]
        story = row.get("story_id") or "общая фаза"
        result = row.get("result")
        lines.extend([f"### {_cell(phase)} · {_cell(story)}", ""])
        if isinstance(result, dict):
            for key, label in (("coverage", "Покрытие"), ("metrics", "Метрики")):
                for name, value in (result.get(key) or {}).items():
                    unit = "%" if key == "coverage" else ""
                    lines.append(f"- {label} · {_cell(name)} — {_cell(value)}{unit}")
            for check in result.get("checks", []):
                command = json.dumps(check.get("argv"), ensure_ascii=False)
                lines.append(f"- {_cell(check.get('purpose', 'Команда'))} · {_cell(command)} · exit={check.get('exit_code')}")
                if check.get("error"):
                    lines.append(f"  Ошибка · {_cell(check['error'])}")
            if result.get("text"):
                lines.extend([str(result["text"]), ""])
            for key, value in result.items():
                if key not in {"coverage", "metrics", "checks", "text"} and value not in (None, "", []):
                    lines.append(f"- {_cell(key)} — {_cell(json.dumps(value, ensure_ascii=False))}")
        elif result:
            lines.append(str(result))
        lines.append("")
    lines.extend(["## Расход Codex", ""])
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


def finish(ctx):
    """Called after the final acceptance decision (or the final enabled phase)."""
    state = ctx.state
    build = ctx.config["phases"]["build"]["enabled"]
    enabled = ctx.config["completion"]["auto_commit"] and build
    if not enabled:
        state["delivery"] = dict(status="disabled", commit=None, merged=False)
    elif not state.get("delivery"):
        changes = [r["result"].get("changed_paths", []) for r in state.get("results", [])
                   if r["phase"] == "build" and isinstance(r.get("result"), dict)]
        message = state.get("commit_message")
        if not message:
            message = ctx.call("Write one Conventional Commits subject line for the accepted work. "
                               "Use type(optional-scope): description. No commentary or Markdown.\n"
                               + ctx.task["prompt"] + "\nChanged files: " + json.dumps(changes, ensure_ascii=False)).strip()
            if not re.fullmatch(r"[a-z]+(?:\([^()\r\n]+\))?!?: [^\s\r\n][^\r\n]*", message):
                raise ValueError("Codex returned an invalid Conventional Commit subject")
            state["commit_message"] = message
            ctx.checkpoint()
        result = finish_delivery(ctx.engine.store, ctx.task["id"], success=True, auto_commit=True,
                                 merge=False, message=message, run_id=ctx.run_id)
        if result["status"] == "no_worktree":
            raise ValueError("Missing task worktree for accepted Build")
        state["delivery"] = dict(result, message=message)
        ctx.checkpoint()
    delivery = state["delivery"]
    if enabled and state.get("merge") and not state.get("merge_checked"):
        # A recorded commit is validated against the worktree on repeated calls.
        if delivery["commit"]:
            merged = finish_delivery(ctx.engine.store, ctx.task["id"], success=True, auto_commit=True,
                                     merge=True, message=delivery["message"], run_id=ctx.run_id)
            delivery["merged"] = merged["merged"]
        state["merge_checked"] = True
        ctx.checkpoint()
    report(ctx)
    return delivery

