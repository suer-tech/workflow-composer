"""Local lexical checks for JavaScript dynamic execution and TLS options."""
import json
import os
from pathlib import Path
import sys


def tokens(source):
    """Yield (literal, line) while keeping quoted code opaque and comment lines counted."""
    i, line = 0, 1
    while i < len(source):
        start = i
        char = source[i]
        if char.isspace():
            line += char == "\n"
            i += 1
            continue
        if source.startswith("//", i):
            i = source.find("\n", i + 2)
            if i < 0:
                return
            continue
        if source.startswith("/*", i):
            end = source.find("*/", i + 2)
            if end < 0:
                return
            i = end + 2
            line += source.count("\n", start, i)
            continue
        i += 1
        if char in "\"'\x60":
            while i < len(source):
                current = source[i]
                i += 1
                if current == char:
                    break
                if current == "\\":
                    i += 1
        elif char.isalnum() or char in "_$":
            while i < len(source) and (source[i].isalnum() or source[i] in "_$"):
                i += 1
        yield source[start:i], line
        line += source.count("\n", start, i)


RULES = {
    ("eval", "("): "dynamic-eval",
    ("new", "Function", "("): "dynamic-function",
    ("rejectUnauthorized", ":", "false"): "tls-verification-disabled",
}
EXCLUDED = {".git", ".wf-composer", ".venv", "node_modules"}


def scan_file(path, root):
    recent = []
    for value, start in tokens(path.read_text(encoding="utf-8-sig")):
        recent.append((value, start))
        recent = recent[-3:]
        for pattern, rule in RULES.items():
            tail = recent[-len(pattern):]
            if tuple(word for word, _ in tail) == pattern:
                yield {"path": path.relative_to(root).as_posix(), "line": tail[0][1], "rule": rule}


def sources(root):
    def fail(error):
        raise error

    for directory, folders, files in os.walk(root, onerror=fail):
        base = Path(directory)
        folders[:] = sorted(name for name in folders if name not in EXCLUDED
                            and (base / name).resolve() == base / name)
        for name in sorted(files):
            path = base / name
            if path.suffix.lower() not in {".js", ".cjs", ".mjs", ".jsx"}:
                continue
            if path.resolve() != path or not path.is_file():
                continue
            yield path


def scan(root):
    findings = []
    count = 0
    omitted = 0
    # The command runner retains 128 KiB. Reserve space for counts and JSON framing.
    remaining = 120 * 1024
    for path in sources(root):
        for finding in scan_file(path, root):
            size = len(json.dumps(finding)) + 2
            if not findings and size > remaining:
                finding["path"] = finding["path"][:1024] + "…"
                finding["path_truncated"] = True
                size = len(json.dumps(finding)) + 2
            if size > remaining:
                omitted += 1
                continue
            findings.append(finding)
            remaining -= size
        count += 1
    if not count:
        raise ValueError("No JavaScript source files found")
    result = {"inspected_files": count, "findings": findings}
    if omitted:
        result["omitted_findings"] = omitted
    return result


if __name__ == "__main__":
    try:
        result = scan(Path.cwd().resolve())
    except (OSError, ValueError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)
    print(json.dumps(result))
    sys.exit(1 if result["findings"] else 0)
