"""Canonical v1 graph used by presets, the inspector, storage and execution."""
from copy import deepcopy
from math import isfinite

from .ocr_tools import NAMES as OCR_TOOLS


PHASES = ("enrich", "architect", "plan", "test_first", "build", "verify", "review", "approve")
DEPEND_ON_BUILD = {"verify", "approve"}
REVIEW_ROLES = ("security", "correctness", "test_completeness", "architecture_compliance")
INPUT_KEYS = ["instruction", "task", "story", "feedback", "rules", "context_pack.md",
              "architecture.md", "plan.md", "verify.json", "check-scope.json", "test_paths.md", "test_design.md", "changes.json", "implementation.md", "route.md", "diagnosis.md"]
CHECKS = ("test", "lint", "mutation", "sast", "dast", "complexity", "coverage")


THINKING = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
PI_TOOLS = ("read", "ls", "find", "grep", "edit", "write", "project_diff", "read_artifact", "run_check", "read_knowledge",
            "story_overview", "story_search", "story_read", "story_note", "project_journal", *OCR_TOOLS)


def active_model_options(value):
    """Old templates and pinned runs can still contain the retired response cap."""
    return {key: setting for key, setting in value.items() if key != "max_tokens"}


def _model_options(value, path):
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected an object")
    options = active_model_options(value)
    for key, setting in options.items():
        field = f"{path}.{key}"
        if key == "thinking":
            _check(THINKING, setting, field)
        elif key == "session":
            _check(("fresh", "continue"), setting, field)
        elif key == "disabled_tools":
            _check(list(PI_TOOLS), setting, field)
        elif key == "transport":
            _check(("auto", "sse", "websocket"), setting, field)
        elif key == "network_retries":
            if type(setting) is not int or not 0 <= setting <= 3:
                raise ValueError(f"{field}: expected 0–3")
        elif key == "temperature":
            if type(setting) not in (int,float) or not 0 <= setting <= 2:
                raise ValueError(f"{field}: expected 0–2")
        elif key in ("timeout", "idle_timeout", "iterations"):
            lo, hi = {"timeout":(1,86400), "idle_timeout":(1,86400), "iterations":(1,1000)}[key]
            if type(setting) is not int or not lo <= setting <= hi:
                raise ValueError(f"{field}: expected {lo}–{hi}")
        else:
            raise ValueError(f"{field}: unknown model parameter")
    return options


def valid_reviewer_name(name):
    """Names are exact identities, including case, spacing and Unicode composition."""
    return (isinstance(name, str) and bool(name.strip()) and "\x00" not in name
            and all(not 0xD800 <= ord(char) <= 0xDFFF for char in name))

# Each rule describes both the value accepted by the inspector and its default.
# A tuple of strings is an enum, a list of strings is a distinct selection.
def _check(rule, value, path):
    if isinstance(rule, dict):
        if not isinstance(value, dict):
            raise ValueError(f"{path}: expected an object")
        unknown = set(value).difference(rule)
        if unknown:
            raise ValueError(f"{path}: unknown fields {list(unknown)}")
        return {
            key: _check(field_rule, value.get(key, default), f"{path}.{key}")
            for key, (field_rule, default) in rule.items()
        }
    if isinstance(rule, tuple):
        valid = value in rule and isinstance(value, str)
    elif isinstance(rule, list):
        valid = (isinstance(value, list) and all(isinstance(item, str) and item in rule for item in value)
                 and len(set(value)) == len(value))
    elif rule == "names":
        valid = (isinstance(value, list) and all(valid_reviewer_name(item) for item in value)
                 and len(set(value)) == len(value))
    elif rule == "reviewer_name":
        valid = valid_reviewer_name(value)
    elif rule in ("inputs","model_options"):
        if not isinstance(value, dict):
            raise ValueError(f"{path}: expected request settings")
        settings = {}
        for name, exclusions in value.items():
            if name != "executor" and (not isinstance(name, str) or not name.startswith(("reviewer:", "gate:"))
                                       or not valid_reviewer_name(name.split(":", 1)[1])):
                raise ValueError(f"{path}: invalid recipient")
            if rule == "inputs":
                settings[name] = _check(INPUT_KEYS, exclusions, f"{path}.{name}")
            else:
                settings[name] = _model_options(exclusions, f"{path}.{name}")
        return deepcopy(settings)
    elif rule == "models":
        if not isinstance(value, dict):
            raise ValueError(f"{path}: expected role-to-model object")
        return {
            _check("reviewer_name", key, path): _check("model", model, f"{path}.{key}")
            for key, model in value.items()
        }
    elif rule == "model":
        valid = value is None or (isinstance(value, str) and bool(value.strip()) and "\x00" not in value)
    elif rule == "text":
        valid = isinstance(value, str) and bool(value.strip())
    elif rule == "bool":
        valid = type(value) is bool
    elif rule in ("count", "positive"):
        valid = type(value) is int and value >= (1 if rule == "positive" else 0)
    elif rule in ("threshold", "percentage"):
        valid = (value is None or (type(value) in (int, float) and value >= 0
                 and (type(value) is int or isfinite(value))
                 and (rule != "percentage" or value <= 100)))
    else:
        raise RuntimeError(f"Unknown schema rule: {rule}")
    if not valid:
        raise ValueError(f"{path}: invalid value for {rule}")
    return deepcopy(value)


_GATE = {
    "mode": (("off", "agent", "human", "hybrid"), "off"),
    "model": ("model", None),
    "reviewers": ("names", ["judge"]),
    "reviewer_models": ("models", {}),
    "max_retries": ("count", 2),
    "human_condition": (("always", "on_findings"), "always"),
}
_PHASE_SETTINGS = {
    "enrich": {
        "briefing": ("bool", True),
        "depth": (("adaptive", "short", "medium", "edge_cases"), "short"),
        "respondent": (("human", "ai_panel"), "human"),
        "code_research": ("bool", False),
        "use_glossary": ("bool", True),
        "use_kb": ("bool", True),
        "enrichment": (("auto", "human_edit"), "auto"),
        "scope_decider": (("agent", "human"), "agent"),
    },
    "architect": {"mermaid": ("bool", False), "use_kb": ("bool", True)},
    "plan": {
        "engine": (("plan.md", "bmad", "openspec", "speckit", "superpowers"), "plan.md"),
        "auto_slice": ("bool", False),
    },
    "test_first": {"cfg": ("bool", False)},
    "build": {"browser_tool": ("bool", False), "max_corrections": ("count", 3)},
    "verify": {
        "update_map": ("bool", False),
        "post_code": ("bool", False),
        "language": ("text", "auto"),
        "checks": (list(CHECKS), ["test", "lint"]),
    },
    "review": {
        "trigger": (("immediate", "pre_commit", "manual"), "immediate"),
        "roles": (list(REVIEW_ROLES), ["correctness"]),
        "adversarial": ("bool", False),
        "clean_runs_required": ("positive", 2),
        "adaptive_rounds": ("bool", False),
        "threshold_verdict": (("pass", "reject"), "pass"),
        "thresholds": ({
            "cyclomatic": ("threshold", None),
            "cognitive": ("threshold", None),
            "duplication": ("percentage", None),
            "crap": ("threshold", None),
        }, {}),
    },
    "approve": {
        "condition": (("always", "any_trigger"), "always"),
        "triggers": (["ddd_core", "security", "contract"], []),
    },
}


def normalise_config(config):
    """Validate an entire graph. Never modify input or persist computed enablement."""
    top = {"schema_version", "preset_name", "completion", "phases"}
    if not isinstance(config, dict) or set(config).difference(top):
        raise ValueError("config: expected a v1 graph object")
    version = config.get("schema_version", 1)
    if type(version) is not int or version != 1:
        raise ValueError("schema_version: unsupported workflow version")
    raw = config.get("phases")
    if not isinstance(raw, dict) or tuple(raw) != PHASES:
        raise ValueError(f"phases: expected these eight keys in order: {PHASES}")
    phases = {}
    for key in PHASES:
        value = raw[key]
        path = f"phases.{key}"
        if not isinstance(value, dict) or "enabled" not in value:
            raise ValueError(f"{path}.enabled: required")
        settings = _PHASE_SETTINGS[key]
        if key == "enrich" and isinstance(value.get("settings"), dict) and "cause_analysis" in value["settings"]:
            settings = {**settings, "cause_analysis": (("off", "single", "independent"), "off")}
        if key == "enrich" and isinstance(value.get("settings"), dict) and "route_decider" in value["settings"]:
            settings = {**settings, "route_decider": (("inherit", "human", "agent", "auto"), "inherit")}
        if key == "enrich" and isinstance(value.get("settings"), dict) and "ocr_agent" in value["settings"]:
            from .ocr_tools import PROMPT as ocr_prompt
            settings = {**settings, "ocr_agent": ("bool", False), "ocr_model": ("model", None),
                        "ocr_prompt": ("text", ocr_prompt)}
        if key == "verify" and isinstance(value.get("settings"), dict) and "directory" in value["settings"]:
            settings = {**settings, "directory": ("text", ".")}
            folder = value["settings"]["directory"]
            if not isinstance(folder, str) or folder != "." and (
                    ":" in folder or "\\" in folder or any(p in ("", ".", "..") for p in folder.split("/"))):
                raise ValueError("Укажите относительный каталог проверок внутри проекта через /")
        if key=="verify" and isinstance(value.get("settings"),dict):
            if "incident_replay" in value["settings"]:
                settings = {**settings, "incident_replay": ("bool", False)}
            for name in ("test_command","lint_command"):
                if name in value["settings"]:
                    settings={**settings,name:("text","")}
        # Legacy API clients edit auto_slice directly. Preserve that representation
        # until a client explicitly selects a decomposition mode.
        if key == "plan" and isinstance(value.get("settings"), dict) and "decomposition_mode" in value["settings"]:
            settings = {**settings, "decomposition_mode": (("existing", "manual", "auto"), "existing")}
        phase = _check({
            "enabled": ("bool", False), "model": ("model", None),
            "settings": (settings, {}), "gate": (_GATE, {}),
            **({"model_options": ("model_options", {})} if "model_options" in value else {}),
            **({"input_exclusions": ("inputs", {})} if "input_exclusions" in value else {}),
        }, value, path)
        if key == "enrich" and phase["settings"].get("cause_analysis","off") != "off":
            phase["settings"]["code_research"] = True
        if key == "plan" and "decomposition_mode" in phase["settings"]:
            phase["settings"]["auto_slice"] = phase["settings"]["decomposition_mode"] == "auto"
        gate = phase["gate"]
        if gate["mode"] in ("agent", "hybrid") and not gate["reviewers"]:
            raise ValueError(f"{path}.gate.reviewers: select at least one reviewer")
        phases[key] = phase
    completion = _check({"auto_commit": ("bool", False), "report": ("bool", True)},
                        config.get("completion", {}), "completion")
    if not completion["report"]:
        raise ValueError("completion.report: the task report is required")
    return {
        "schema_version": 1,
        "preset_name": _check("text", config.get("preset_name", "custom"), "preset_name"),
        "phases": phases,
        "completion": completion,
    }


def factory_preset(name):
    """Create one independent factory graph, with all eight editable phase records."""
    names = {
        "fast": "fast", "fast track": "fast", "standard": "standard",
        "standard sdd": "standard", "deep": "deep", "deep engineering": "deep",
        "review": "review",
    }
    canonical = names.get(name.strip().casefold()) if isinstance(name, str) else None
    if canonical is None:
        raise ValueError("Unknown factory preset")
    active = {"review"} if canonical == "review" else {"enrich", "plan", "build", "verify", "review"}
    deep = canonical == "deep"
    phases = {key: {"enabled": deep or key in active} for key in PHASES}
    if canonical == "review":
        phases["review"]["settings"] = {"clean_runs_required": 1}
    elif canonical == "fast":
        phases["enrich"]["settings"] = {"depth": "adaptive"}
        phases["review"]["settings"] = {"adaptive_rounds": True}
    else:
        phases["enrich"]["settings"] = {"depth": "edge_cases" if deep else "medium", "code_research": True}
        phases["plan"]["settings"] = {"engine": "bmad"}
        phases["verify"]["settings"] = {"post_code": not deep}
    if deep:
        phases["architect"].update(settings={"mermaid": True},
                                   gate={"mode": "hybrid", "reviewers": ["architecture_compliance"]})
        phases["test_first"]["settings"] = {"cfg": True}
        phases["verify"]["settings"]["checks"] = ["test", "lint", "mutation", "sast", "complexity"]
        phases["review"]["settings"] = {"adversarial": True, "roles": list(REVIEW_ROLES)}
        phases["approve"]["settings"] = {"condition": "any_trigger", "triggers": ["ddd_core"]}
    return normalise_config({"preset_name": canonical, "phases": phases})


def factory_presets():
    return {name: factory_preset(name) for name in ("fast", "standard", "deep", "review")}


def effective_phases(config):
    """Compute launch order without erasing any of the user's saved switches."""
    phases = normalise_config(config)["phases"]
    return [
        key for key in PHASES if phases[key]["enabled"]
        and (key not in DEPEND_ON_BUILD or phases["build"]["enabled"])
    ]
