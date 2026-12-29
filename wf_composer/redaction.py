"""Secret filtering shared by terminal output and both fixed remote readers."""


def clean(value, hidden="[redacted]", address="[redacted]"):
    """Filter nested records from the processing adapter, including before transfer."""
    if isinstance(value, dict):
        return {key: clean(item, hidden, address) for key, item in value.items()
                if isinstance(key, str) and not any(part in key.casefold() for part in _OMIT_KEYS)
                and not sensitive(key)}
    if isinstance(value, list):
        return [clean(item, hidden, address) for item in value]
    return mask(value, hidden, address) if isinstance(value, str) else value


_OMIT_KEYS = "key secret passw token cookie auth header url prompt raw_response base64".split()
_ASSIGNMENTS = ("password", "passwd", "secret", "secretkey", "apikey", "authorization",
                "cookie", "token", "credential", "credentials")
_LINKS = ("https://", "http://", "postgres://", "postgresql://", "redis://", "file://")
_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_BASE64 = str.maketrans({c: "x" for c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+/_-"})
_HINTS = (":", "=", "bearer", "basic", "sk-", "ghp_", "gho_", "ghu_", "ghs_", "ghr_", "eyj")


def _word(c):
    return c.isalnum() or c in "_-"


def _skip(text, pos, predicate):
    while pos < len(text) and predicate(text[pos]):
        pos += 1
    return pos


def _assignment(text, separator, terminal):
    end = separator
    while end and text[end-1].isspace():
        end -= 1
    if end and text[end-1] in "\"'":
        end -= 1
    start = end
    while start and _word(text[start-1]):
        start -= 1
    if not text[start:end].replace("-", "").replace("_", "").endswith(_ASSIGNMENTS):
        return None
    pos = _skip(text, separator+1, str.isspace)
    if pos == len(text):
        return None
    if terminal:
        # CLI output may contain a multi-word value with embedded punctuation.
        end = text.find("\n", pos)
        return pos, len(text) if end < 0 else end
    if text[pos] in "\"'":
        quote = text[pos]
        pos += 1
        while pos < len(text):
            if text[pos] == quote:
                return start, pos + 1
            pos += 2 if text[pos] == "\\" else 1
        return start, len(text)
    for prefix in ("basic", "bearer"):
        end = pos + len(prefix)
        if text.startswith(prefix, pos) and end < len(text) and text[end].isspace():
            pos = _skip(text, end, str.isspace)
            break
    return start, _skip(text, pos, lambda c: not c.isspace() and c not in ",;")


def _token(text, pos):
    if text.startswith(("sk-", "ghp_", "gho_", "ghu_", "ghs_", "ghr_"), pos):
        stop = _skip(text, pos, _word)
        if stop - pos >= (13 if text[pos] == "s" else 16):
            return stop
    if text.startswith("eyj", pos) and (not pos or not _word(text[pos-1])):
        end = _skip(text, pos, _word)
        for _ in range(2):
            if not text.startswith(".", end) or end + 1 == len(text) or not _word(text[end+1]):
                return None
            end = _skip(text, end+1, _word)
        return end
    return None


def _spans(text, hidden, address):
    # ASCII folding preserves offsets even for strings whose Unicode case fold expands.
    text = text.translate(_LOWER)
    if not any(hint in text for hint in _HINTS):
        return
    i = 0
    while i < len(text):
        c = text[i]
        if c in ":=":
            span = _assignment(text, i, address is None)
            if span:
                yield *span, hidden
                i = span[1]
                continue
        if c == "b" and text.startswith(("bearer", "basic"), i):
            pos = i + (6 if text[i+1] == "e" else 5)
            if pos < len(text) and text[pos].isspace():
                start = _skip(text, pos, str.isspace)
                end = _skip(text, start, lambda ch: not ch.isspace())
                if end > start:
                    yield start if address is None else i, end, hidden
                    i = end
                    continue
        if c in "sge":
            end = _token(text, i)
            if end:
                yield i, end, hidden
                i = end
                continue
        if c in "hprf" and address is not None and text.startswith(_LINKS, i):
            end = _skip(text, i, lambda ch: not ch.isspace())
            yield i, end, address
            i = end
            continue
        if c == ":" and text.startswith("://", i):
            end = _skip(text, i+3, lambda ch: not ch.isspace() and ch != "/")
            at = text.rfind("@", i+3, end)
            if at > i+3:
                yield i+3, at, hidden
                i = at
                continue
        if c == ";" and text.startswith(";base64,", i):
            start = i
            while start and text[start-1] != "," and not text[start-1].isspace():
                start -= 1
            header = text.rfind("data:", start, i)
            if header >= 0:
                end = _skip(text, i, lambda ch: not ch.isspace())
                yield header, end, hidden
                i = end
                continue
        i += 1


def _mask_binary(text):
    if len(text) < 512:
        return text
    # Locate long opaque binary runs in C. Keep adjacent punctuation intact.
    folded = text.translate(_BASE64)
    parts, pos = [], 0
    while (start := folded.find("x" * 512, pos)) >= 0:
        end = _skip(folded, start+512, lambda c: c == "x")
        parts.extend((text[pos:start], "[binary omitted]"))
        pos = end + (2 if text.startswith("==", end) else int(text.startswith("=", end)))
    return "".join([*parts, text[pos:]])


def _private_keys(text, hidden):
    # Mask multiline blocks before a CLI assignment can consume just the header.
    folded = text.translate(_LOWER)
    pos = 0
    while (start := folded.find("begin ", pos)) >= 0:
        header = folded.find("private key", start, start + 120)
        if header < 0:
            pos = start + 6
            continue
        footer = folded.find("-----end ", header)
        end = folded.find("private key-----", footer) if footer >= 0 else -1
        pos = end + len("private key-----") if end >= 0 else len(text)
        if start >= 5 and text[start-5:start] == "-----":
            start -= 5
        yield start, pos, hidden


def _replace(text, spans):
    parts, pos = [], 0
    for start, end, replacement in spans:
        parts.extend((text[pos:max(pos, start)], replacement))
        pos = end
    return "".join([*parts, text[pos:]]) if parts else text


def mask(text, hidden="[redacted]", address=None, *, binary=False):
    """Keep normal CLI URLs. Document readers supply an address mask to hide complete URLs."""
    text = _replace(text, _private_keys(text, hidden))
    text = _replace(text, _spans(text, hidden, address))
    return _mask_binary(text) if binary else text


def sensitive(text):
    return next(_private_keys(text, ""), None) is not None or next(_spans(text, "", None), None) is not None
