"""Request an editable workflow proposal from the shared Codex adapter."""

import json

from .config import factory_preset, factory_presets, normalise_config


def _unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON key in router response: {key}")
        obj[key] = value
    return obj


def route_config(adapter=None, *, prompt, modules, current, workspace, model=None):
    """Return a validated proposal. The caller owns editor state and launch."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("A task prompt is required")
    if not isinstance(modules, (list, tuple)) or any(
        not isinstance(module, str) or not module.strip() for module in modules
    ):
        raise ValueError("Affected modules must be a list of names")
    selected = normalise_config(current)
    if adapter is None:
        from .codex import run_codex
        adapter = run_codex
    inputs = {
        "task": prompt,
        "affected_modules": list(modules),
        "current": selected,
        "presets": factory_presets(),
    }
    instruction = (
        "You select a workflow for the supplied software task. Use only the supplied JSON "
        "data. Do not execute the task, run commands, read files, or invoke tools. "
        "Return a single JSON object with rationale (nonempty text in the language of "
        "the task) and exactly one of preset (a key in presets) or config (a complete "
        "valid configuration in the same schema and phase order). Give a concrete reason "
        "based on task scope and affected modules. Prefer a named preset when applicable.\n"
    )
    result = adapter(
        workspace=workspace, prompt=instruction + json.dumps(inputs, ensure_ascii=False),
        model=model, writable=False,
    )
    if not isinstance(result, dict):
        raise ValueError("Invalid response from Codex router")
    if result.get("status") != "ok":
        raise ValueError(result.get("error") or "Codex router failed")
    try:
        answer = json.loads(result.get("text"), object_pairs_hook=_unique_keys)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid router JSON: {exc}") from exc
    if not isinstance(answer, dict) or set(answer) not in (
        {"preset", "rationale"}, {"config", "rationale"},
    ):
        raise ValueError("Router must return a rationale and exactly one preset or config")
    reason = answer["rationale"]
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("Router rationale is required")
    if "preset" in answer:
        name = answer["preset"]
        if not isinstance(name, str) or name not in factory_presets():
            raise ValueError("Unknown router preset")
        proposed = factory_preset(name)
    else:
        proposed = normalise_config(answer["config"])
    return {"config": proposed, "rationale": reason.strip()}
