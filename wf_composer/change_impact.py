"""Import edges from immutable git objects. They are evidence, not a scope decision."""
import ast
from collections import defaultdict
from io import BytesIO
import json
import os
from pathlib import PurePosixPath as Path
import posixpath

from .git_ops import _git, _names
from .static_javascript import tokens

JS = (".js", ".cjs", ".mjs", ".jsx", ".ts", ".cts", ".mts", ".tsx")
_IGNORE = {".wf-composer", ".git", "node_modules", ".venv", "__pycache__", "vendor"}


def test_name(path):
    name = Path(path).name
    if name.endswith(".py"):
        return name.startswith("test") or name.endswith("_test.py")
    return (name.endswith(JS) and ("__tests__" in Path(path).parts
            or any(t in name.split(".")[:-1] for t in ("spec", "test")))) or name.endswith("_test.go")


def files(root, tree):
    out = {}
    for entry in _git(root, "ls-tree", "-r", "-z", tree).stdout.split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        mode, _, oid = meta.split()
        name = os.fsdecode(name)
        if mode in (b"100644", b"100755") and _IGNORE.isdisjoint(Path(name).parts):
            out[name] = oid
    return out


def _sources(root, objects):
    # One git process per batch. Do not execute project code, load local plugins or follow links.
    for start in range(0, len(objects), 128):
        batch = objects[start:start + 128]
        stream = BytesIO(_git(root, "cat-file", "--batch", data=b"".join(oid+b"\n" for oid in batch)).stdout)
        for oid in batch:
            ref, kind, size = stream.readline().split()
            if ref != oid or kind != b"blob":
                raise ValueError("Недоступен исходный файл карты импортов")
            yield oid, stream.read(int(size))
            stream.read(1)


def _python(module):
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield 0, alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                yield node.level, node.module
            for alias in node.names:
                if alias.name != "*":
                    yield node.level, ".".join(filter(None, (node.module, alias.name)))
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            fn = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if fn in ("__import__", "import_module") and isinstance(node.args[0].value, str):
                yield 0, node.args[0].value


def _functions(module):
    """Names are references for selection. Parameterized cases remain a group."""
    for node in module.body:
        if isinstance(node, (ast.FunctionDef,ast.AsyncFunctionDef)) and node.name.startswith("test"):
            yield node.name
        if isinstance(node, ast.ClassDef):
            for fn in node.body:
                if isinstance(fn, (ast.FunctionDef,ast.AsyncFunctionDef)) and fn.name.startswith("test"):
                    yield node.name + "::" + fn.name


def _javascript(data):
    prev = before = ""
    for word, _ in tokens(data.decode("utf-8-sig")):
        if (word.startswith(("'","\"", "\x60")) and (prev in ("from", "import")
                or prev == "(" and before in ("require", "import"))):
            yield word[1:-1]
        before, prev = prev, word


def _edges(paths, parsed):
    modules = defaultdict(set)
    for name in paths:
        if name.endswith(".py"):
            parts = Path(name[:-3].removesuffix("/__init__")).parts
            for i in range(len(parts)):
                modules[".".join(parts[i:])].add(name)
    for name, oid in paths.items():
        parent = Path(name).parent
        for spec in parsed.get((oid, name.endswith(".py")), ()):
            if name.endswith(".py"):
                level, module = spec
                if level:
                    if level > len(parent.parts):
                        continue
                    module = ".".join((*parent.parts[:len(parent.parts)-level+1], module))
                for target in modules.get(module, ()):
                    if target != name:
                        yield name, target
            elif spec.startswith(("./","../")):
                base = posixpath.normpath(posixpath.join(str(parent), spec))
                candidates = [base, *(base + suffix for suffix in JS), *(base + "/index" + suffix for suffix in JS)]
                if base.endswith(".js"):
                    candidates.extend([base[:-3]+".ts",base[:-3]+".tsx"])
                for target in candidates:
                    if target in paths:
                        yield name, target
                        break


def _walk(graph, roots):
    seen = set(roots)
    stack = list(roots)
    while stack:
        other = graph.get(stack.pop(), set()) - seen
        stack.extend(other)
        seen.update(other)
    return seen - roots


def story_changes(ctx):
    snapshot = ctx.state["snapshot"]
    changed = set(_names(ctx.workspace, "diff", "--no-renames", "--no-ext-diff", "--no-textconv",
                         "--name-only", "-z", snapshot["head"], snapshot["tree"], "--"))
    # Keep earlier iterations of this Story. The last Build may only have touched one of its files.
    own, others = set(), set()
    for row in ctx.state.get("results", ()):
        if row["phase"] not in ("build", "test_first"):
            continue
        bucket = own if row.get("story_id") == ctx.sid else others
        for key in ("changed_paths","test_files"):
            bucket.update(row["result"].get(key, ()))
    own.update(ctx.state.get("post_code_tests", {}).get(ctx.sid, ()))
    return sorted(changed - (others - own))


def inspect(ctx):
    snap = ctx.state["snapshot"]
    changed = set(story_changes(ctx))
    old, new = (files(ctx.workspace, snap[k]) for k in ("head", "tree"))
    parsed, errors, functions = {}, [], {}
    for py, suffix in ((True, ".py"), (False, JS)):
        objects = {oid: name for mapping in (old, new) for name, oid in mapping.items() if name.endswith(suffix)}
        for oid, data in _sources(ctx.workspace, list(objects)):
            try:
                if py:
                    module = ast.parse(data)
                    parsed[oid, py] = list(_python(module))
                    functions[oid] = list(_functions(module))
                else:
                    parsed[oid, py] = list(_javascript(data))
            except (ValueError, SyntaxError, UnicodeError, RecursionError):
                errors.append(objects[oid])
    forward, reverse = defaultdict(set), defaultdict(set)
    edges = [set(_edges(paths, parsed)) for paths in (old,new)]
    for src, dst in edges[0] | edges[1]:
        forward[src].add(dst)
        reverse[dst].add(src)
    callers, providers = _walk(reverse, changed), _walk(forward, changed)
    consumers = {p for p in callers if p in new and test_name(p)}
    used = set().union(*(forward[p] for p in changed))
    adjacent = set().union(*(reverse[p] for p in used))
    report = dict(snapshot=snap, story=ctx.sid, changed=sorted(changed), deleted=sorted(changed-new.keys()),
                  imports={p:sorted(forward[p]) for p in sorted(changed)},
                  imported_by={p:sorted(reverse[p]) for p in sorted(changed)},
                  consumer_tests=sorted(consumers), provider_tests=sorted(
                      p for p in adjacent - consumers - changed if p in new and test_name(p)),
                  parse_errors=sorted(set(errors)),
                  limitations="Static Python and relative JS/TS imports, before and after. Check runtime wiring, "
                              "re-exports, aliases, fixtures, plugins, other languages and external contracts in source.")
    names = {path:functions[oid] for path,oid in new.items()
             if test_name(path) and functions.get(oid)}
    report["test_function_counts"] = {p:len(names[p]) for p in sorted(consumers | adjacent | changed) if p in names}
    sources, targets = changed | providers, changed | callers
    relevant = {edge for edge in edges[0] | edges[1] if edge[0] in sources or edge[1] in targets}
    graph = dict(report, consumers=sorted(callers), providers=sorted(providers), test_functions=names,
                 edges=[dict(source=a,target=b,before=(a,b) in edges[0],after=(a,b) in edges[1])
                        for a,b in sorted(relevant)])
    ctx.artifact("impact.json", json.dumps(graph, ensure_ascii=False, indent=2))
    return report, set(new)
