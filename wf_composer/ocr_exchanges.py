"""Pure functions shipped with the fixed reader. Redact before crossing SSH."""
import json

if globals().get("__package__"):
    from .redaction import mask

_SERVICES = {"agent", "llm_gateway", "ocr", "correction", "passport_vision"}
_INPUT = set("""model messages instructions questions state input contents system system_instruction prompt
    systemInstruction tools tool_choice tool_config toolConfig parallel_tool_calls temperature
    response_format generationConfig generation_config reasoning_effort stream n top_p top_k seed
    stop max_tokens max_completion_tokens max_output_tokens text fields document frequency_penalty presence_penalty""".split())
_OUTPUT = set("""model provider choices answers candidates content output output_text result fields
    finish_reason status type error message text refusal usage usageMetadata""".split())
_PRIVATE = ("password", "passwd", "secret", "authorization", "cookie", "header", "apikey", "credential",
            "privatekey", "accesstoken", "base64", "binary", "image", "inlinedata", "rawresponse",
            "filedata", "url", "signature")
_HIDDEN = {"reasoning", "reasoningdetails", "reasoningcontent", "thinking", "thought", "thoughts",
           "analysis", "metadata", "auth", "key", "token", "encryptedcontent"}
_PAGE = 32000
_BATCH = 24


def _visible_key(key):
    if not isinstance(key, str):
        return False
    compact = key.casefold().replace("-", "").replace("_", "")
    return (compact not in _HIDDEN and not key.lower().endswith(("_token", "-token"))
            and not any(part in compact for part in _PRIVATE)
            and mask(key, address="[redacted]", binary=True) == key)


def _masked_document(text):
    # The trace writer masks HTTP links, preserving all other characters.
    result, start = [], 0
    for pos, char in enumerate(text):
        if pos < start or char not in "hH" or not text[pos:pos+8].lower().startswith(("http://", "https://")):
            continue
        result.extend((text[start:pos], "[external URL omitted]"))
        start = pos
        while start < len(text) and not text[start].isspace():
            start += 1
    return "".join([*result, text[start:]])


def sanitize(value):
    if isinstance(value, dict):
        if value.get("thought") is True or value.get("type") in (
                "reasoning", "thinking", "redacted_thinking", "analysis", "input_image", "image_url"):
            return {"omitted": True}
        return {k: sanitize(v) for k, v in value.items() if _visible_key(k)}
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    if isinstance(value, str):
        # Structured extraction often arrives as JSON inside a tool argument.
        if value.lstrip().startswith(("{", "[")):
            try:
                parsed = json.loads(value)
                cleaned = sanitize(parsed)
                if parsed == cleaned:
                    return value
                return json.dumps(cleaned, ensure_ascii=False, separators=(",", ":"))
            except ValueError:
                pass
        return mask(value, address="[redacted]", binary=True)
    return value


def _visible(body, allowed):
    if isinstance(body, dict):
        return sanitize({k: v for k, v in body.items() if k in allowed})
    return sanitize(body) if isinstance(body, (list, str)) else None


def sanitize_selection(selection):
    """Validate the fixed reader's envelope without parsing a partial JSON token."""
    if "fragment" not in selection:
        return sanitize(selection)
    # Each complete body has already been sanitized before serialization. A
    # second redaction pass over the split JSON can erase punctuation or change
    # offsets. Accept only a reader page, never extra fields from its envelope.
    fragment = selection["fragment"]
    if not isinstance(fragment, str) or any(type(selection.get(key)) is not int
            for key in ("call", "page", "pages", "offset", "total_chars")):
        raise ValueError("Invalid model page")
    offset = selection["offset"]
    length = selection["total_chars"]
    pages = (length + _PAGE - 1) // _PAGE
    if (selection["call"] < 1 or not 0 <= selection["page"] < pages
            or pages != selection["pages"] or offset != selection["page"] * _PAGE
            or len(fragment) != min(_PAGE, length - offset)
            or selection.get("more_pages") is not (selection["page"] + 1 < pages)):
        raise ValueError("Inconsistent model page")
    return {key: selection[key] for key in
            ("call", "fragment", "offset", "page", "pages", "total_chars", "more_pages")}


def _groups(events):
    # Correlate by the external_call span, never by adjacency or model name.
    groups = {}
    for index, event in enumerate(events):
        meta = event.payload or {}
        key = (meta.get("delivery"), meta.get("attempt"), meta.get("parent"))
        groups.setdefault(key if key[-1] else (index,), []).append((index, event))
    calls = []
    for group in groups.values():
        if len(group) == 2 and group[0][1].step_name == "request" and group[1][1].step_name == "response":
            calls.append(group)
        else:
            calls.extend([entry] for entry in group)
    return sorted(calls, key=lambda group: group[0][0])


def _payload(event, read):
    meta = event.payload or {}
    if meta.get("artifact") == "sealed" and meta.get("event_id"):
        try:
            payload = read(meta["event_id"])
            if isinstance(payload, dict):
                return payload
        except Exception:
            pass  # An expired or damaged artifact must not hide the rest of the trace.
    return {}


def _availability(side, group, payload):
    if not payload:
        event = next((e for _, e in group if e.step_name == side), None)
        if event is None:
            return "missing_event"
        return "unavailable" if (event.payload or {}).get("artifact") == "sealed" else "not_stored"
    if payload.get("body") is None:
        return "transport_error" if payload.get("error") else "missing_body"
    return "available"


def _item(number, group, read, detail, source_text):
    sides = {e.step_name: _payload(e, read) for _, e in group}
    services = {p["service"] for p in sides.values() if isinstance(p.get("service"), str)}
    if services and not services <= _SERVICES:
        return None
    first, last = group[0][1], group[-1][1]
    result = dict(call=number, at=first.created_at.isoformat(), attempt=(first.payload or {}).get("attempt"),
                  status=last.status)
    for side in ("request", "response"):
        result[side+"_status"] = _availability(side, group, sides.get(side))
    if len(services) != 1:
        return dict(result, request_available=False, response_available=False, unavailable=True)
    service = next(iter(services))
    req, resp = sides.get("request", {}), sides.get("response", {})
    request = req.get("body") if req.get("service") == service else None
    response = resp.get("body") if resp.get("service") == service else None
    model = next((v["model"] for v in (request, response)
                  if isinstance(v, dict) and isinstance(v.get("model"), str)), None)
    result.update(service=service, model=sanitize(model),
                  request_available=request is not None, response_available=response is not None)
    if isinstance(request, dict) and isinstance(request.get("questions"), dict):
        result["questions"] = [k for k in request["questions"] if k.isascii() and k.isidentifier() and k[0].isalpha() and k.islower()
                               and _visible_key(k)]
    state = request.get("state") if isinstance(request, dict) else None
    if isinstance(state, dict) and isinstance(state.get("document"), str) and source_text:
        # The trace writer masks URLs before storing the request. Do not normalize
        # whitespace, dates or punctuation: they can change the interpretation.
        document = state["document"]
        if document == source_text:
            result["text_comparison"] = "exact"
        elif document == _masked_document(source_text):
            result["text_comparison"] = "matches_after_url_redaction"
        else:
            result["text_comparison"] = "different"
    if detail:
        result.update(request=_visible(request, _INPUT), response=_visible(response, _OUTPUT))
    else:
        # A compact index is not an excerpt of a model response. Omit an
        # oversized column as a whole and point to the exact, pageable call.
        for key in ("model", "questions"):
            if key in result and len(json.dumps(result[key], ensure_ascii=False)) > 400:
                if key == "questions":
                    result["question_count"] = len(result[key])
                del result[key]
                result["full_view"] = f"get_model_calls(call={number}, view='full')"
    return result


def selection(events, read, call=None, page=0, source_text=None):
    if type(page) is not int or page < 0:
        return {"error": "Invalid page."}
    groups = _groups(events)
    if call is None:
        start = page * _BATCH
        pages = max(1, (len(groups) + _BATCH - 1) // _BATCH)
        if page >= pages:
            return {"error": "No such page.", "pages": pages}
        items = [_item(i, group, read, False, source_text)
                 for i, group in enumerate(groups[start:start + _BATCH], start + 1)]
        return dict(calls=[v for v in items if v], page=page, pages=pages, more_pages=page + 1 < pages)
    if type(call) is not int or not 1 <= call <= len(groups):
        return {"error": "Unknown call. List get_model_calls first."}
    result = _item(call, groups[call - 1], read, True, source_text)
    if not result:
        return {"error": "Not a model call."}
    data = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    pages = (len(data) + _PAGE - 1) // _PAGE
    if page >= pages:
        return {"error": "No such page.", "pages": pages}
    if pages > 1:
        start = page * _PAGE
        result = dict(call=call, fragment=data[start:start + _PAGE], offset=start, total_chars=len(data))
    return dict(result, page=page, pages=pages, more_pages=page + 1 < pages)
