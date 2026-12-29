"""Resolve the Verify executor's explicit references to recorded Story measurements."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from . import journal_tools


def binding(ctx, item, purpose):
    """Bind the runner, its environment and any operator-approved scope to the measurement."""
    project = item.get("cwd", ".")
    state = ctx.state
    inputs = [purpose, project, item.get("language"), item["argv"], item.get("detected"), item.get("script_revision"),
              item.get("sha256"), state.get("environment_profile"), ctx.item.get("verify_scope")]
    if purpose == "test":
        inputs.extend([state.get("check_choices", {}).get(project), bool(state.get("factory", {}).get("ocr_proof"))])
    if purpose == "dast":
        # A local HAR is outside the measured git tree.
        har = Path(item["argv"][-1])
        if not har.is_file():
            return None
        digest = sha256()
        with har.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        inputs.append(digest.hexdigest())
    return sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def history(ctx):
    """The run's results are the same attempt records exposed by the Story journal."""
    state = ctx.state
    if "story_read" not in journal_tools.permissions(ctx.config, "verify", "verify_scope", "executor"):
        return
    for row in reversed(state.get("results", ())):
        if (row.get("phase") != "verify" or row.get("story_id") != ctx.sid
                or not row.get("attempt_id") or row["attempt_id"] == ctx.item.get("id")
                or row.get("outcome") == "pending" or not state.get("snapshot")
                or row.get("snapshot") != state["snapshot"]):
            continue
        result = row.get("result") or {}
        if result.get("verified_snapshot") != state["snapshot"]:
            continue
        for check in result.get("checks", ()):
            # A reused measurement is always cited by its original attempt.
            if (not check.get("binding") or check.get("reused_from") or check.get("exit_code") is None
                    or not isinstance(check.get("output"), str)):
                continue
            proof = None
            if check["purpose"] == "test" and state.get("factory", {}).get("ocr_proof"):
                proof = result.get("branch_report") or {}
                if (proof.get("tree") != state["snapshot"]["tree"] or proof.get("base") != state["snapshot"]["head"]
                        or proof.get("pytest_exit") != check["exit_code"] or not isinstance(proof.get("evidence"), list)):
                    continue
            yield row["attempt_id"], check, proof


def options(ctx, item, spec, prior):
    identity = binding(ctx, item, spec["purpose"])
    for attempt, check, _ in prior:
        if check["binding"] != identity or check.get("check_id") != spec["id"]:
            continue
        scope = check.get("scope") or {}
        yield dict(attempt_id=attempt, exit_code=check["exit_code"], mode=scope.get("mode", "full"),
                   files=len(scope.get("files", [])), warning=check.get("measurement_warning"))


def read(ctx, item, selection):
    """Revalidate after a restart. Never substitute a run or execute an unrequested command."""
    identity = binding(ctx, item, selection["purpose"])
    for attempt, check, proof in history(ctx):
        if (attempt != selection["attempt_id"] or check.get("check_id") != selection["id"]
                or check["binding"] != identity):
            continue
        result = dict(deepcopy(check), reused_from=attempt)
        if proof:
            # Keep the original raw report immutable. The new analyst supplies
            # fresh links to the current graph, even on a map-only correction.
            source = dict(artifact="branch-report.json", attempt_id=attempt, map_sha256=proof.get("map_sha256"))
            current = ctx.data.get("branch_map") or {}
            result["branch_report"] = dict(deepcopy(proof), reused_from=source, map_sha256=current.get("sha256"))
        return result
    raise ValueError("Исходный замер Verify недоступен или изменились условия проверки " + selection["id"])
