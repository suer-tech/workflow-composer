"""Small read-only comparison of OCR event revisions with a pinned local HEAD."""
import ast
import json
import os
import subprocess
from difflib import SequenceMatcher
from pathlib import Path

from .ocr_formats import revision as valid_revision
from .ocr_source import redact

_ROOT = "OCR-document-parser/src/ocr_platform/"
_LIMIT = 10_000
# Only source files used in extraction, validation and delivery. A profile string
# from a trace must never become part of a Git pathspec or an object expression.
_SHARED = {
    "services/field_review.py": 1400,
    "services/validation_service.py": 1800,
    "services/extraction_agent.py": 1300,
    "services/field_retries.py": 550,
    "api/main.py": 700,
    "orchestration/run_processor.py": 700,
}
_FILES = {
    "rtk": {
        **_SHARED,
        "services/case_lookup.py": 3700,
        "config/pipelines/profiles/rtk.yaml": 1050,
        "services/extraction_agent.py": 1200,
        "services/rtk_identity.py": 700,
        "services/rtk_amounts.py": 700,
    },
    "rtk2": {
        "services/rtk2_contract.py": 3450,
        "config/pipelines/profiles/rtk2.yaml": 1100,
        "services/rtk2_postprocessing.py": 500,
        **_SHARED,
    },
    "bankruptcy_application": {
        **_SHARED,
        "services/extraction_agent.py": 700,
        "services/bankruptcy_application.py": 700,
        "services/bankruptcy_application_llm.py": 700,
        "config/pipelines/profiles/bankruptcy_application.yaml": 700,
    },
}
_DELIVERY = {
    "api/main.py": {"profile_field_issues", "review_requirement"},
    "services/validation_service.py": {"profile_field_issues"},
    "orchestration/run_processor.py": {"validate_fields", "review_requirement", "_trigger_webhook_safely"},
}


def _git(root, *args, data=b""):
    # Never consult remote promisor packs or inherit a different repository,
    # custom helpers, replacement objects or command-line config from the host.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="",
               GIT_NO_LAZY_FETCH="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_GRAFT_FILE=os.devnull)
    return subprocess.run(
        ["git", "--no-pager", "--no-replace-objects", "--literal-pathspecs",
         "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false",
         "-C", str(root), *args], input=data, capture_output=True, timeout=6, check=True, env=env,
    ).stdout


def _tree(root, sha, paths):
    files = {}
    for row in _git(root, "ls-tree", "-lz", "--full-tree", sha, "--", *paths).split(b"\0"):
        if not row:
            continue
        meta, name = row.split(b"\t", 1)
        path = name.decode("utf8")
        mode, kind, oid, size = meta.split()
        if path not in paths or mode not in (b"100644", b"100755") or kind != b"blob" or int(size) > 400_000:
            raise ValueError
        files[path] = oid
    return files


def _blobs(root, ids):
    # Raw Git blobs only. No checkout, filters, diff/textconv drivers or author metadata.
    if not ids:
        return {}
    raw = _git(root, "cat-file", "--batch", data=b"".join(oid + b"\n" for oid in ids))
    result = {None: []}
    for oid in ids:
        header, _, raw = raw.partition(b"\n")
        actual, kind, length = header.split()
        size = int(length)
        if actual != oid or kind != b"blob" or b"\0" in raw[:size]:
            raise ValueError
        result[oid] = raw[:size].decode("utf8").splitlines()
        raw = raw[size + 1:]
    return result


def _excerpt(before, after, budget):
    """Sample each changed hunk before expanding it. The model judges relevance."""
    lines = []
    for tag, a, b, c, d in SequenceMatcher(None, before, after).get_opcodes():
        if tag == "equal":
            continue
        for sign, source, start, stop in (("-", before, a, b), ("+", after, c, d)):
            for idx in range(start, stop):
                line = source[idx]
                if line.strip() and len(line) <= 280:
                    lines.append((idx-start, f"{sign}{idx+1} {redact(line)}"))
    keep = []
    for index in sorted(range(len(lines)), key=lambda i: lines[i][0]):
        cost = len(lines[index][1]) + 1
        if cost <= budget:
            keep.append(index)
            budget -= cost
    return "\n".join(lines[i][1] for i in sorted(keep))


def _delivery(root, current):
    """Locate calls in Python syntax, ignoring comments and text in string literals."""
    refs = {}
    blobs = _blobs(root, {current[_ROOT+p] for p in _DELIVERY if _ROOT+p in current})
    for path, names in _DELIVERY.items():
        if _ROOT + path not in current:
            continue
        try:
            tree = ast.parse("\n".join(blobs[current[_ROOT + path]]))
        except (SyntaxError, ValueError, RecursionError):
            continue
        numbers = set()
        for call in ast.walk(tree):
            if isinstance(call, ast.Call):
                func = call.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
                if name in names:
                    numbers.add(call.lineno)
        if numbers:
            refs[_ROOT+path] = sorted(numbers)[:8]
    return refs


def _origins(root, base, head, path, sample):
    numbers = sorted(int(line.partition(" ")[0]) for line in sample.splitlines() if line.startswith("+"))
    if not numbers:
        return {}
    # Incremental blame only emits ranges and metadata. Extract the hash and
    # final line numbers, discard all author / commit metadata and boundary rows.
    raw = _git(root, "-c", "blame.ignoreRevsFile=", "blame", "--incremental", "--no-textconv",
               "--no-progress", "-L", f"{numbers[0]},{numbers[-1]}", base + ".." + head, "--", path)
    origins = {}
    for row in raw.splitlines():
        columns = row.split()
        if len(columns) != 4 or len(columns[0]) not in (40, 64):
            continue
        oid, original, start, count = columns
        if (not all(c in b"0123456789abcdef" for c in oid)
                or not all(n.isdigit() for n in (original, start, count))):
            continue
        if oid.decode("ascii") == base:
            continue
        selected = [n for n in numbers if int(start) <= n < int(start) + int(count)]
        if selected:
            origins.setdefault(oid[:12].decode("ascii"), []).extend(selected)
    return {oid: sorted(rows) for oid, rows in origins.items()}


def _one(root, revision, head, paths, current, limit):
    # Disambiguation searches objects, unlike a revision parser which can prefer
    # a tag or branch with the same spelling as an abbreviated event SHA.
    ids = _git(root, "rev-parse", "--disambiguate=" + revision).decode("ascii").splitlines()
    if len(ids) != 1 or _git(root, "cat-file", "-t", ids[0]).strip() != b"commit":
        return {"revision": revision, "status": "unavailable", "reason": "Коммит не найден или неоднозначен."}
    base = ids[0]
    if base == head:
        return {"revision": base, "status": "same_revision"}
    try:
        _git(root, "merge-base", "--is-ancestor", base, head)
    except subprocess.CalledProcessError:
        return {"revision": revision, "status": "unavailable", "reason": "Родство с HEAD не подтверждено."}
    old = _tree(root, base, paths)
    changed = [p for p in paths if old.get(p) != current.get(p)]
    if not changed:
        return {"revision": base, "status": "no_changes", "files": []}
    blobs = _blobs(root, {tree[p] for tree in (old, current) for p in changed if p in tree})
    files = []
    weights = sum(paths[p] for p in changed)
    remaining = limit - 285 * len(changed)
    for path in changed:
        weight = paths[path]
        budget = max(100, int(remaining * weight / weights))
        sample = _excerpt(blobs[old.get(path)], blobs[current.get(path)], budget)
        commits = _git(root, "rev-list", "--max-count=8", base + ".." + head, "--", path)
        files.append({"path": path, "commits": [k[:12] for k in commits.decode("ascii").splitlines()],
                      "added_by": _origins(root, base, head, path, sample), "diff": sample})
        remaining -= len(sample)
        weights -= weight
    return {"revision": base, "status": "ok", "files": files}


def comparison(workspace, revisions, profile):
    """Accept only OCR event revisions, never a user prompt or shell expression."""
    def unavailable(reason):
        return {"status": "unavailable", "reason": reason}

    if not isinstance(profile, str) or profile not in _FILES:
        return unavailable("Для профиля нет списка разрешённых исходников.")
    if isinstance(revisions, str):
        revisions = [revisions]
    if not isinstance(revisions, (tuple, list, set)) or not revisions:
        return unavailable("В событиях нет ревизии OCR.")
    if any(not isinstance(r, str) or not valid_revision(r.lower()) for r in revisions):
        return unavailable("Недопустимый формат ревизии OCR.")
    keys = sorted({r.lower() for r in revisions})
    paths = {_ROOT + p: spec for p, spec in _FILES[profile].items()}
    try:
        if not workspace or str(workspace).startswith(("//", "\\\\")):
            return unavailable("Нет локального рабочего дерева.")
        root = Path(workspace).resolve(strict=True)
        if not (root / ".git").exists() or Path(_git(root, "rev-parse", "--show-toplevel").decode().strip()).resolve() != root:
            return unavailable("Ожидается корень рабочего дерева OCR.")
        head = _git(root, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
        current = _tree(root, head, paths)
        if not current:
            return unavailable("Разрешённые исходники профиля отсутствуют в HEAD.")
        result = [_one(root, rev, head, paths, current, 9200 // min(3, len(keys))) for rev in keys[:3]]
        refs = _delivery(root, current) if profile == "bankruptcy_application" and any(
            item["status"] == "ok" for item in result) else {}
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return unavailable("Не удалось безопасно прочитать локальную историю OCR.")
    states = {item["status"] for item in result}
    status = "ok" if "ok" in states else "no_changes"
    if len(states) == 1:
        status = result[0]["status"]
    if len(keys) > 3 or "unavailable" in states and len(states) > 1:
        status = "partial"
    report = {"status": status, "profile": profile, "head": head, "comparisons": result,
              "reason": "Выборка изменений разрешённых файлов. - строка ревизии события, + строка HEAD. "
                        "commits — история файла в диапазоне, added_by — последний коммит каждой строки + в HEAD."}
    if refs:
        report["get_webhook_head_lines"] = refs
    if status == "unavailable":
        report["reason"] = result[0]["reason"]
    if len(keys) > 3:
        report["reason"] += " Показаны три из " + str(len(keys)) + " ревизий."
    while len(json.dumps(report, ensure_ascii=False)) > _LIMIT:
        files = [f for item in result for f in item.get("files", [])]
        biggest = max(files, key=lambda f: len(f["diff"]))
        if not biggest["diff"]:
            return unavailable("Слишком много изменений для краткой сверки.")
        lines = biggest["diff"].splitlines()
        last = lines.pop()
        if last.startswith("+"):
            n = int(last.split()[0])
            for oid in list(biggest["added_by"]):
                group = biggest["added_by"][oid]
                if n in group:
                    group.remove(n)
                if not group:
                    del biggest["added_by"][oid]
        biggest["diff"] = "\n".join(lines)
    return report
