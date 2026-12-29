"""Read-only, bounded checks used by both sides of the Enrich routing decision."""
from uuid import UUID
from subprocess import TimeoutExpired

from . import factory_stats, git_ops, ocr_gate, ocr_source, ocr_tools
from .ocr_formats import revision

_GIT_FAILURE = (OSError, ValueError, TimeoutExpired)


def commit_in_base(root, sha, base):
    if not revision(sha) or not revision(base):
        return False
    try:
        # A short hash is acceptable only if Git resolves it unambiguously to a commit.
        commit = git_ops._line(root, "rev-parse", "--verify", sha+"^{commit}")
        return git_ops._git(root, "merge-base", "--is-ancestor", commit, base, codes=(0,1)).returncode == 0
    except _GIT_FAILURE:
        return False


def compare(root, versions, base):
    result = {"base": (base or "")[:12], "events": versions, "status": "unknown"}
    if len(versions) != 1 or not revision(versions[0]) or not revision(base):
        return result
    try:
        event = git_ops._line(root, "rev-parse", "--verify", versions[0]+"^{commit}")
        head = git_ops._line(root, "rev-parse", "--verify", base+"^{commit}")
        if event == head:
            return dict(result, status="same")
        changed = git_ops._line(root, "diff", "--no-ext-diff", "--no-textconv", "--name-only",
                                event, head, "--").splitlines()
        # Even when the prompt has not changed the input builder or profile may have.
        checked = {}
        for file in ("services/field_review.py", "services/field_retries.py", "services/extraction_agent.py"):
            path = "OCR-document-parser/src/ocr_platform/"+file
            if git_ops._git(root, "cat-file", "-e", head+":"+path, codes=(0,1,128)).returncode == 0:
                checked[file] = "changed" if path in changed else "same"
        return dict(result, status="different", checked=checked, changed=changed[:40], total=len(changed))
    except _GIT_FAILURE:
        return dict(result, status="unavailable")


def similar(ctx, profile, field, target):
    """Compare field signals only for references opened by an agent."""
    refs = ocr_tools.references(ctx)
    opened = getattr(ctx, "data", {}).get("ocr_opened")
    # Older saved investigations only recorded selected refs, without a separate browsing history.
    selected = [refs[i] for i in opened if 0 < i < len(refs)] if opened is not None else refs[1:]
    if not selected:
        return {"available":False}
    pinned = set(selected)
    rows = []
    try:
        for offset in range(0, len(selected), 50):
            batch = selected[offset:offset+50]
            query = dict(ids=batch, limit=len(batch), similar=False, signal_field=field)
            rows.extend(ocr_source._read(ctx.engine.store, ctx.task["project_id"], query))
    except (ValueError, OSError):
        return {"available":False}
    result = dict(available=True, compared=0, matching=0, different=0, incomplete=0,
                  read=0, unreadable=0, field=field, presence={}, filled=0)
    keys = [k for k in ("null", "presence", "retries", "issue") if k in target]
    seen = {refs[0]}
    for row in rows:
        try:
            uid = str(UUID(row["id"]))
        except (ValueError,KeyError,AttributeError,TypeError):
            continue
        if uid in seen or uid not in pinned or row.get("profile")!=profile:
            continue
        seen.add(uid)
        check = row.get("signal")
        if not isinstance(check,dict) or not check:
            result["unreadable"] += 1
            continue
        result["read"] += 1
        if check.get("null") is False:
            result["filled"] += 1
        status = check.get("presence")
        if status:
            counts = result["presence"]
            counts[status] = counts.get(status, 0) + 1
        # A filled field can skip JEV, and an absent field need not have a retry counter.
        # One known difference suffices. Missing observations never prove equality.
        if any(k in check and check[k] != target[k] for k in keys):
            result["different"] += 1
        elif keys and all(k in check for k in keys):
            result["matching"] += 1
        else:
            result["incomplete"] += 1
            continue
        result["compared"] += 1
    result["unreadable"] += len(pinned - seen)
    return result


def gather(ctx):
    facts = ctx.state.setdefault("route_facts", {})
    disabled = ctx.config["phases"]["enrich"].get("model_options", {}).get("executor", {}).get("disabled_tools", [])
    invoke = ocr_tools.reviewer_reader(ctx, "route_evidence", disabled)
    if invoke and "field_checks" not in facts:
        # A paused case opened with an older Composer may predate structured observations.
        primary = invoke("get_processing", {})
        trace = invoke("get_trace", {})
        facts.update(ocr_gate.observations(dict(primary,events=trace.get("events",[]))),
                     profile=primary.get("profile"))
    data = {"git":compare(ctx.workspace, facts.get("event_revisions",[]), ctx.task.get("base_sha")),
            "facts":facts, "history":{} if ctx.state.get("factory",{}).get("isolated_history")
            else factory_stats.prior(ctx.engine.store, ctx.task, facts)}
    profile, field = factory_stats.signature(ctx.task, facts, statistics=False)
    target = facts.get("field_checks", {}).get(field)
    if (invoke and profile and target and facts.get("verdict") != "confirmed"
            and not {"find_similar","get_processing"}.intersection(disabled)):
        data["similar"] = similar(ctx, profile, field, target)
    return data
