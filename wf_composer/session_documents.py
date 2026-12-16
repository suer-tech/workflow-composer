"""Reuse whole, unchanged Story inputs only with evidence from the local session."""
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import UUID

from .model_context import Prompt, part


DOCUMENTS = ("context_pack.md", "architecture.md", "plan.md")


def digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _codex_messages(root, sid, workspace):
    if str(UUID(sid)) != sid:
        return set()
    paths = list(root.glob(f"*/*/*/rollout-*-{sid}.jsonl"))
    if not paths:
        raise FileNotFoundError
    if len(paths) != 1 or not paths[0].resolve().is_relative_to(root):
        return set()
    hashes = set()
    with paths[0].open(encoding="utf-8") as file:
        header = json.loads(next(file))
        meta = header["payload"]
        if (header["type"] != "session_meta" or meta["id"] != sid or meta["source"] != "exec"
                or Path(meta["cwd"]).resolve() != workspace):
            return set()
        for line in file:
            row = json.loads(line)
            data = row.get("payload", {})
            if row["type"] not in ("response_item", "turn_context", "event_msg", "world_state",
                                    "token_usage_record", "compacted"):
                return set()
            if row["type"] == "compacted" or (row["type"] == "event_msg" and
                    data.get("type") in ("context_compacted", "thread_rolled_back")):
                hashes.clear()
            elif row["type"] == "response_item" and data.get("type") == "message" and data.get("role") == "user":
                content = data["content"]
                if len(content) == 1 and content[0]["type"] == "input_text":
                    hashes.add(digest(content[0]["text"]))
    return hashes


def _pi_messages(root, sid, workspace):
    path = root / sid
    if path.name != sid or path.suffix != ".jsonl" or path.resolve().parent != root:
        return set()
    hashes = set()
    parent = None
    with path.open(encoding="utf-8") as file:
        header = json.loads(next(file))
        if (header["type"] != "session" or header["version"] != 3 or
                not sid.endswith("_" + header["id"] + ".jsonl") or Path(header["cwd"]).resolve() != workspace):
            return set()
        for line in file:
            row = json.loads(line)
            # Only a linear, uncompacted SDK session is unambiguous.
            if row["parentId"] != parent or row["type"] not in ("message", "model_change", "thinking_level_change"):
                return set()
            parent = row["id"]
            if row["type"] == "message" and row["message"]["role"] == "user":
                content = row["message"]["content"]
                if isinstance(content, str):
                    hashes.add(digest(content))
                elif len(content) == 1 and content[0]["type"] == "text":
                    hashes.add(digest(content[0]["text"]))
    return hashes


def verified_history(previous, workspace, pi_home, model, prompt):
    """None means the session file disappeared. An empty set requires full inputs."""
    if not previous.get("session_id") or not previous.get("documents") or previous.get("requested_model") != model:
        return set()
    # Leave room for the assignment, tools and response. Usage is the last
    # context measurement, never cumulative billing for a multi-step call.
    remaining = previous.get("remaining_context", 0)
    try:
        sid = previous["session_id"]
        if pi_home is not None:
            messages = _pi_messages((pi_home / "sessions").resolve(), sid, workspace.resolve())
        else:
            home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
            messages = _codex_messages((home / "sessions").resolve(), sid, workspace.resolve())
        if remaining < len(prompt.encode("utf-8")) + 8192 or previous.get("last_message") not in messages:
            return set()
        return messages
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, StopIteration, RecursionError):
        return set()


def prepare(prompt, previous, paths, verified, *, pi=False):
    """Return the exact outbound message, private journal rows and pending receipts."""
    pieces = getattr(prompt, "parts", ())
    if not any(p["artifact"] in DOCUMENTS and p["label"] == p["artifact"] for p in pieces):
        return prompt, [], {}
    old = previous.get("documents", {})
    parts, rows, documents = [], [], {}
    for piece in pieces:
        name = piece["artifact"]
        if name not in DOCUMENTS or piece["label"] != name:
            parts.append(piece)
            continue
        text = piece["text"]
        version = digest(text)
        prior = old.get(name, {})
        source = f"read_artifact({name})" if pi else paths.get(name)
        ref = (f"{name} · SHA-256 {version}. Use the unchanged full document from this session. "
               f"If unavailable, read it in full via {source} before proceeding.")
        can_reuse = (source and prior.get("version") == version and prior.get("origin") in verified
                     and len(ref) < len(text))
        if can_reuse:
            parts.append(part("В истории · " + name, piece["source"], ref, piece["before"], name))
            documents[name] = prior
        else:
            parts.append(piece)
            documents[name] = {"version": version}
        rows.append(dict(name=name, version=version, mode="history" if can_reuse else "full",
                         characters=len(text), omitted=len(text)-len(ref) if can_reuse else 0))
    message = Prompt(parts)
    origin = digest(message)
    for doc in documents.values():
        doc.setdefault("origin", origin)
    return message, rows, documents


def receipt(result, model, documents, snapshot, prompt):
    session = {k:result.get(k) for k in ("session_id", "session_usage")}
    if not documents or not session["session_id"]:
        return session
    session.update(requested_model=model, documents=documents, last_message=digest(prompt))
    usage = snapshot.get("usage")
    if isinstance(usage, list):
        usage = usage[-1] if usage else None
    window = snapshot.get("context_window")
    if isinstance(usage, dict) and type(window) is int:
        incoming, outgoing = usage.get("input_tokens"), usage.get("output_tokens")
        if type(incoming) is int and incoming > 0 and type(outgoing) is int and outgoing >= 0:
            session["remaining_context"] = window - incoming - outgoing
    return session
