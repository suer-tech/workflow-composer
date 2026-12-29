"""Bounded views derived from the trace itself, never from another agent's verdict."""
import json

PAIR_LIMIT = 3000
INDEX_LIMIT = 12000


def size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


def _values(fields):
    # Preserve the distinction between an explicit null and a missing key.
    return {k: ("null" if v is None else "empty" if v == "" else "non_null")
            for k, v in fields.items() if not k.endswith(("_reasoning", "_confidence", "_quote"))}


def _functions(response):
    for choice in _list(response.get("choices")):
        message = _mapping(_mapping(choice).get("message"))
        for tool in _list(message.get("tool_calls")):
            function = _mapping(_mapping(tool).get("function"))
            args = function.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except (ValueError, RecursionError):
                    continue
            if isinstance(args, dict):
                yield {"function":function.get("name"), "field_states":_values(args)}


def compact(pair, focus=()):
    """Omit whole sections when necessary. Never truncate a rule or infer missing values."""
    request, response = _mapping(pair.get("request")), _mapping(pair.get("response"))
    result = {k:v for k,v in pair.items() if k not in ("request","response","fragment","questions")}
    result.update(view="summary", full_view="get_model_calls(call=..., view='full')")
    omitted = []

    def add(key, value):
        if not value:
            return
        if size(value) + size(result) + len(key) < PAIR_LIMIT - 240:
            result[key] = value
        else:
            omitted.append(key)

    state = _mapping(request.get("state"))
    if isinstance(state.get("document"), str):
        result["document_characters"] = len(state["document"])
    add("questions", request.get("questions"))
    add("answers", response.get("answers"))
    add("state_fields", list(_mapping(state.get("fields"))))
    functions = list(_functions(response))
    add("tool_results", functions)
    if response.get("choices") and not functions:
        omitted.append("choices")
    messages = [_mapping(m) for m in _list(request.get("messages"))]
    add("messages", [dict(role=m.get("role"), characters=len(str(m.get("content") or ""))) for m in messages])
    descriptions = {}
    for tool in _list(request.get("tools")):
        params = _mapping(_mapping(_mapping(tool).get("function")).get("parameters"))
        for key, schema in _mapping(params.get("properties")).items():
            if key in focus and isinstance(_mapping(schema).get("description"), str):
                descriptions[key] = schema["description"]
    add("field_instructions", descriptions)
    if omitted:
        result["omitted"] = omitted
    return result
