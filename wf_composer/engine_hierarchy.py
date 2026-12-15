"""Optimistically versioned accepted and editable epic/story trees."""
import json
from contextlib import closing

from .codex import run_codex
from .story_order import metadata, ordered
from .engine_storage import tx
from .phase_content import parse_hierarchy, proposal_prompt


class HierarchyConflict(ValueError):
    """The editor's revision no longer describes the task."""


def validate_hierarchy(value, *, draft=False):
    if not isinstance(value, list):
        raise ValueError("epics must be a list")
    seen = set()

    def node(item):
        if not isinstance(item, dict):
            raise ValueError("Expected a hierarchy node")
        result = {}
        for key in ("id", "title", "description"):
            text = item.get(key, "")
            if not isinstance(text, str):
                raise ValueError(f"{key} must be a string")
            if not draft and key != "description" and not text.strip():
                raise ValueError(f"Missing hierarchy {key}")
            result[key] = text if draft else text.strip()
        if not draft:
            if result["id"] in seen:
                raise ValueError(f"Duplicate hierarchy ID: {result['id']}")
            seen.add(result["id"])
        return result

    epics = []
    for item in value:
        epic = node(item)
        stories = item.get("stories")
        if not isinstance(stories, list):
            raise ValueError("stories must be a list")
        epic["stories"] = [dict(node(story), **metadata(story)) for story in stories]
        epics.append(epic)
    if not draft:
        ordered(epics)
    return epics


class HierarchyService:
    def __init__(self, store, runner=None):
        self.store = store
        self.runner = runner or run_codex
        with tx(store) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS engine_hierarchy(
                task_id TEXT PRIMARY KEY REFERENCES tasks(id), revision INTEGER NOT NULL,
                hierarchy_json TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS engine_hierarchy_drafts(
                task_id TEXT PRIMARY KEY REFERENCES tasks(id), draft_json TEXT NOT NULL)""")

    @staticmethod
    def _read(db, task_id):
        row = db.execute("""SELECT h.revision,h.hierarchy_json,d.draft_json
            FROM tasks t LEFT JOIN engine_hierarchy h ON h.task_id=t.id
            LEFT JOIN engine_hierarchy_drafts d ON d.task_id=t.id WHERE t.id=?""",
                         (task_id,)).fetchone()
        if row is None:
            raise KeyError(task_id)
        return {"revision": row["revision"] or 0, "accepted": json.loads(row["hierarchy_json"] or "[]"),
                "draft": json.loads(row["draft_json"] or "null")}

    def get(self, task_id):
        with closing(self.store.connect()) as db:
            return self._read(db, task_id)

    @staticmethod
    def _check(state, revision):
        if revision is None:
            return
        if type(revision) is not int or revision < 0:
            raise ValueError("Expected a non-negative integer hierarchy revision")
        if revision != state["revision"]:
            raise HierarchyConflict("Task hierarchy has changed. Reload the current revision.")

    def _update(self, task_id, action, tree, revision):
        with tx(self.store) as db:
            return self.update_in_transaction(db, task_id, action, tree, revision)

    def update_in_transaction(self, db, task_id, action, tree, revision):
        state = self._read(db, task_id)
        self._check(state, revision)
        if action == "draft":
            state["draft"] = validate_hierarchy(tree, draft=True)
            db.execute("""INSERT INTO engine_hierarchy_drafts VALUES(?,?)
                ON CONFLICT(task_id) DO UPDATE SET draft_json=excluded.draft_json""",
                       (task_id, json.dumps(state["draft"], ensure_ascii=False)))
        else:
            if action == "accept":
                state["accepted"] = validate_hierarchy(state["draft"] if tree is None else tree)
            state["draft"] = None
            db.execute("DELETE FROM engine_hierarchy_drafts WHERE task_id=?", (task_id,))
        state["revision"] += 1
        db.execute("""INSERT INTO engine_hierarchy(task_id,revision,hierarchy_json) VALUES(?,?,?)
            ON CONFLICT(task_id) DO UPDATE SET revision=excluded.revision,
            hierarchy_json=excluded.hierarchy_json""",
                   (task_id, state["revision"], json.dumps(state["accepted"], ensure_ascii=False)))
        return state

    def save(self, task_id, hierarchy, *, revision=None):
        return self.accept(task_id, hierarchy, revision=revision)

    def save_draft(self, task_id, hierarchy, *, revision=None):
        return self._update(task_id, "draft", hierarchy, revision)

    def accept(self, task_id, hierarchy=None, *, revision=None):
        return self._update(task_id, "accept", hierarchy, revision)

    def discard(self, task_id, *, revision=None):
        return self._update(task_id, "discard", None, revision)

    def propose(self, task_id, model=None, *, revision=None):
        state = self.get(task_id)
        self._check(state, revision)
        with closing(self.store.connect()) as db:
            row = db.execute("""SELECT t.prompt,p.path FROM tasks t JOIN projects p ON t.project_id=p.id
                               WHERE t.id=?""", (task_id,)).fetchone()
        if row is None:
            raise KeyError(task_id)
        result = self.runner(workspace=row["path"], model=model, prompt=proposal_prompt(row), writable=False)
        if result.get("status") != "ok":
            raise RuntimeError(result.get("error") or "Hierarchy proposal failed")
        tree = parse_hierarchy(result["text"])
        return self.save_draft(task_id, tree, revision=state["revision"])
