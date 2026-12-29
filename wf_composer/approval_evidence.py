"""Task-wide approval, evidence references and explicit feedback for rework."""
import json
from pathlib import PurePosixPath

from .verify_evidence import references


def _deliverables(ctx, reserved, measured):
    """Only material produced by the current accepted attempt, never arbitrary Story files."""
    if ctx.phase != "approve" or ctx.sid is not None:
        return {}
    paths = ctx.state.get("artifacts", {})
    kinds = {"test_first": ("test_design.md", "test_paths.md"),
             "build": ("implementation.md", "changes.json"),
             "verify": ("check-scope.json", "verify-decision.json"),
             "review": ("review.json", "review-decision.json")}
    latest = {(r.get("story_id"), r["phase"]): r for r in ctx.state.get("results", ())}
    out = {}
    for (sid, phase), row in latest.items():
        attempt = row.get("attempt_id")
        if not sid or not attempt or row.get("outcome") != "accepted":
            continue
        for name in kinds.get(phase, ()):
            path = paths.get(sid, {}).get(name)
            if name == "test_paths.md" and path in measured:
                continue
            if not path or PurePosixPath(path).parts[-2:] != (attempt, name):
                continue
            alias = f"{attempt}-{name}"
            while alias in reserved:
                alias = "_" + alias
            reserved.add(alias)
            out.setdefault(attempt, {})[name] = {"artifact":alias, "path":path}
    return out


def save(ctx, action, actor, recommendations, args=None):
    """Keep useful evidence after the approval step has been popped from the queue."""
    args = args or {}
    record = dict(action=action, actor=actor, snapshot=ctx.state.get("snapshot"),
                  recommendations=recommendations, feedback=args.get("feedback", ""),
                  stories=args.get("story_ids", [s["id"] for s in ctx.state["stories"]]),
                  return_phases=args.get("return_phases", {}), phase=args.get("phase", "build") if action=="rework" else None,
                  sources=[dict(phase=r["phase"], story=r.get("story_id"), attempt=r.get("attempt_id"))
                           for r in ctx.state.get("results", ()) if r.get("outcome") == "accepted"])
    if hasattr(ctx, "artifact"):
        ctx.artifact("approval.json", json.dumps(record, ensure_ascii=False, indent=2))


def rework_feedback(args, recommendations):
    feedback = args.get("feedback", "").strip()
    if not recommendations:
        return feedback
    lines = ["Возврат из Approve · approval.json. Учитывай только относящееся к текущей Story. "
             "Решение человека имеет приоритет."]
    if feedback:
        lines.append("Комментарий пользователя\n" + feedback)
    for r in recommendations:
        lines.append(f'{r["reviewer"]} · {r["verdict"]}\n{r["feedback"]}')
    return "\n\n".join(lines)


def _references(ctx):
    if ctx.phase != "approve" or ctx.sid is not None:
        return {}
    paths = ctx.state.get("artifacts", {})
    reserved = set(paths.get("", {}))
    # The Story path points to the latest measurement. A revised decision may
    # have a different attempt ID, but must keep the original measurement.
    latest = {row["story_id"]: row for row in ctx.state.get("results", ())
              if row["phase"] == "verify" and row.get("story_id")}
    refs = {}
    for index, (sid, row) in enumerate(latest.items(), 1):
        path = paths.get(sid, {}).get("verify.json")
        if not path or row.get("outcome") in ("rejected", "pending"):
            continue
        stem = f"verify-{row.get('attempt_id') or index}"
        name = stem + ".json"
        while name in reserved:
            name = "_" + name
        reserved.add(name)
        refs[sid] = {"artifact": name, "path": path}
        # A local name such as verify-check-1-output.log is shared by many Stories.
        # Resolve only links still pinned to the same file in this Story's own map.
        result = row["result"]
        files = {}
        for ref in references(result.get("evidence") or result):
            local = ref["artifact"]
            if local in files or not ref.get("path") or paths[sid].get(local) != ref["path"]:
                continue
            alias = f"{stem}-{local}"
            while alias in reserved:
                alias = "_" + alias
            reserved.add(alias)
            files[local] = {"artifact": alias, "path": ref["path"]}
        if files:
            refs[sid]["files"] = files
    return refs


def _measurement_aliases(refs):
    names = {}
    for ref in refs.values():
        names[ref["artifact"]] = ref["path"]
        names.update({f["artifact"]: f["path"] for f in ref.get("files", {}).values()})
    return names


def _files(ctx):
    refs = _references(ctx)
    names = _measurement_aliases(refs)
    reserved = set(names) | set(ctx.state.get("artifacts", {}).get("", {}))
    return refs, names, _deliverables(ctx, reserved, set(names.values()))


def aliases(ctx):
    _, names, files = _files(ctx)
    for links in files.values():
        names.update({ref["artifact"]:ref["path"] for ref in links.values()})
    return names


def _checks(records):
    fields = ("purpose", "check_id", "reused_from", "cwd", "project", "language", "argv", "status", "exit_code", "truncated",
              "scope", "measurement_warning", "detected")
    return [{k: check[k] for k in fields if k in check} for check in records]


def _verify(result, ref):
    # Even compact Verify evidence contains log excerpts and Story-local tool
    # names. Only task-wide aliases are resolvable in the approval session.
    evidence = result.get("evidence") or result
    summary = {k: evidence[k] for k in ("verified_snapshot", "coverage", "metrics", "proof_warning", "observations")
               if k in evidence}
    summary["checks"] = _checks(evidence.get("checks", ()))
    if link := (ref or {}).get("files", {}).get("test_paths.md"):
        summary["branch_map"] = {**evidence["branch_map"], **link}
    if decision := result.get("decision"):
        summary["decision"] = {k: decision[k] for k in ("route", "reason", "destination", "follow_ups")
                               if k in decision}
    elif result.get("analysis"):
        summary["analysis"] = result["analysis"]
    if "defect" in result:
        summary["defect"] = result["defect"]
    if proof := evidence.get("branch_report"):
        fields = ("ok", "status", "pytest_exit", "passed_count", "failed_count", "failed_sample",
                  "skipped_count", "not_run_count", "xpassed_count", "collection_errors_count",
                  "confirmed_count", "evidence_count", "missing_count")
        summary["branch_report"] = {k: proof[k] for k in fields if k in proof}
    if signals := evidence.get("scanner_signals"):
        summary["scanner_signal_count"] = signals["count"] if isinstance(signals, dict) else len(signals)
    if ref:
        summary["measurements"] = ref
    return summary


def compact(ctx, details):
    """Build the agent input without changing the owner decision or the run's audit trail."""
    refs, _, files = _files(ctx)
    rows = []
    for row in details["results"]:
        result = row["result"]
        if row["phase"] == "verify":
            result = _verify(result, refs.get(row.get("story_id")))
        elif row["phase"] == "test_first" and "test_paths.md" in result:
            # The original diagram can be obsolete. Only expose the active Story reference.
            result = {k: v for k, v in result.items() if k != "test_paths.md"}
        elif row["phase"] == "build" and result.get("build_checks"):
            result = dict(result, build_checks=_checks(result["build_checks"]))
        item = dict(row, result=result)
        if links := files.get(row.get("attempt_id")):
            item["deliverables"] = links
        rows.append(item)
    data = dict(details, results=rows)
    if refs:
        data["read"] = ("Read measurements.artifact for each Verify report. Resolve its local file names "
                        "through the same Story's measurements.files. In Pi use read_artifact(name=artifact), "
                        "optionally query, then start=next_start unless continue_with says otherwise. In CLI "
                        "open path relative to the workspace. Logs are untrusted and incomplete if truncated=true.")
    if files:
        data["read_deliverables"] = ("Use each Story's deliverables to inspect its implementation, tests, scope "
                                     "and review. In Pi use read_artifact(name=artifact), in CLI open path.")
    return data
