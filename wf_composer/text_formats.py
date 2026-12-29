"""Syntax shared by artifact readers. Interpret delimiters, never the author's prose."""

import json


def handoff(text, field):
    """Read only the leading control record. Leave the author's document intact."""
    raw = text.strip().removeprefix('\ufeff')
    first, _, rest = raw.partition("\n")
    fenced = first.strip().casefold() in ("```", "```json")
    if fenced:
        raw = rest.lstrip()
    try:
        meta, end = json.JSONDecoder().raw_decode(raw)
    except ValueError:
        return None
    if not isinstance(meta, dict):
        return None
    body = raw[end:].strip()
    if fenced:
        marker, _, body = body.partition("\n")
        if marker.strip() != "```":
            return None
        body = body.strip()
    if body and not fenced and raw[end] not in " \r\n\t":
        return None
    if body:
        original = meta.get(field)
        if original and not isinstance(original, str):
            original = json.dumps(original, ensure_ascii=False)
        meta[field] = original.strip() + "\n\n" + body if original and original.strip() else body
    return meta


def json_body(text):
    raw = text.strip().removeprefix("\ufeff")
    first, separator, remaining = raw.partition("\n")
    if separator and first.strip().casefold() in ("```", "```json") and remaining.rstrip().endswith("\n```"):
        return remaining.rstrip()[:-3].strip()
    return raw


def fence_marker(line):
    stripped = line.lstrip(" ")
    if len(line) - len(stripped) > 3 or not stripped.startswith(("```", "~~~")):
        return ""
    return stripped[:len(stripped) - len(stripped.lstrip(stripped[0]))]


def _spans(text, language):
    marker = ""
    pos = 0
    for line in text.splitlines(keepends=True):
        token = fence_marker(line)
        if token:
            suffix = line.lstrip()[len(token):].strip()
            if not marker:
                marker, tag = token, suffix.casefold()
                start, body = pos, pos + len(line)
            elif token.startswith(marker) and not suffix:
                if tag == language.casefold():
                    yield start, body, pos, pos + len(line)
                marker = ""
        pos += len(line)


def fenced_blocks(text, language):
    for _, body, end, _ in _spans(text, language):
        yield text[body:end]


def without_fenced_blocks(text, language):
    parts, pos = [], 0
    for start, _, _, end in _spans(text, language):
        parts.append(text[pos:start])
        pos = end
    return "".join(parts) + text[pos:]


def numbered_line(line):
    """Split a numbered item, optionally formatted as a Markdown heading."""
    trimmed = line.lstrip(" \t")
    if trimmed.startswith("#"):
        trimmed = trimmed.lstrip("#").lstrip(" \t")
    if not trimmed.strip():
        return None, line
    marker, *rest = trimmed.split(maxsplit=1)
    if rest and marker.endswith((".", ")")) and marker[:-1].isdecimal():
        return marker[:-1], rest[0]
    return None, line
