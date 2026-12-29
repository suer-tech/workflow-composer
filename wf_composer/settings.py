"""Persist independent editor configurations and immutable per-role prompt versions."""

from contextlib import closing, contextmanager
import json
from importlib.resources import files

from .config import PHASES, normalise_config, valid_reviewer_name


_CATALOG = json.loads(files("wf_composer").joinpath("static", "default-prompts.json").read_text("utf-8"))


def effective_prompts(overrides):
    """Version zero is bundled. Freeze the resolved text for each new run."""
    snapshot = {}
    for phase in PHASES:
        saved = overrides.get(phase, {})
        defaults = _CATALOG["phases"][phase]
        records = snapshot[phase] = {}
        for role in ("executor", "reviewer"):
            text = defaults[role] + "\n\n" + _CATALOG[role + "Rules"]
            records[role] = {"version": 0, "text": text}
        # A project-wide reviewer instruction also governs roles without a saved override.
        if "reviewer" not in saved:
            for name, focus in _CATALOG["reviewers"].items():
                text = "\n\n".join((defaults["reviewer"], focus, _CATALOG["reviewerRules"]))
                records["reviewer:" + name] = {"version": 0, "text": text}
        records.update(saved)
    return snapshot


_TABLES = (
    """CREATE TABLE IF NOT EXISTS project_workflows (
        project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
        config_json TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS templates (
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        config_json TEXT NOT NULL,
        PRIMARY KEY(project_id, name))""",
    """CREATE TABLE IF NOT EXISTS workflow_configs (
        task_id TEXT PRIMARY KEY NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        config_json TEXT NOT NULL)""",
)

_PROMPT_TABLE = """CREATE TABLE IF NOT EXISTS prompt_versions (
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        phase TEXT NOT NULL,
        role TEXT NOT NULL CONSTRAINT valid_prompt_role_v3 CHECK(
            role IN ('executor','reviewer') OR (
                typeof(role) = 'text' AND substr(role, 1, 9) = 'reviewer:' AND
                length(trim(substr(role, 10), char(9,10,11,12,13,28,29,30,31,32,133,160,
                    5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,
                    8232,8233,8239,8287,12288))) > 0 AND
                instr(role, char(0)) = 0)),
        version INTEGER NOT NULL CHECK(version > 0),
        text TEXT NOT NULL,
        PRIMARY KEY(project_id, phase, role, version))"""

def _name(value):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError("Template name must be non-empty text")
    return value.strip()


def _role(phase, role):
    if (phase not in PHASES or not isinstance(role, str)
            or (role not in ("executor", "reviewer")
                and not (role.startswith("reviewer:") and valid_reviewer_name(role[9:])))):
        raise ValueError("Unknown prompt phase or role")


class SettingsService:
    def __init__(self, store):
        self.store = store
        with self._transaction() as db:
            for statement in _TABLES:
                db.execute(statement)
            schema = db.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='prompt_versions'"
            ).fetchone()
            if schema and "valid_prompt_role_v3" not in schema["sql"]:
                db.execute("ALTER TABLE prompt_versions RENAME TO prompt_versions_legacy")
                db.execute(_PROMPT_TABLE)
                db.execute("""INSERT INTO prompt_versions(project_id, phase, role, version, text)
                              SELECT project_id, phase, role, version, text FROM prompt_versions_legacy""")
                db.execute("DROP TABLE prompt_versions_legacy")
            elif schema is None:
                db.execute(_PROMPT_TABLE)

    @contextmanager
    def _transaction(self):
        with closing(self.store.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def _read_config(self, query, keys):
        with closing(self.store.connect()) as db:
            row = db.execute(query, keys).fetchone()
        if row is None:
            raise KeyError(keys[-1])
        return normalise_config(json.loads(row["config_json"]))

    def save_workflow(self, task_id, config):
        value = normalise_config(config)
        with self._transaction() as db:
            db.execute(
                """INSERT INTO workflow_configs(task_id, config_json) VALUES (?, ?)
                   ON CONFLICT(task_id) DO UPDATE SET config_json=excluded.config_json""",
                (task_id, json.dumps(value, ensure_ascii=False, allow_nan=False)),
            )
        return value

    def get_workflow(self, task_id):
        return self._read_config(
            "SELECT config_json FROM workflow_configs WHERE task_id=?", (task_id,)
        )

    def project_workflow(self, project_id):
        from .config import factory_preset
        try:
            return self._read_config("SELECT config_json FROM project_workflows WHERE project_id=?", (project_id,))
        except KeyError:
            return factory_preset("fast")

    def save_project_workflow(self, project_id, config, prompts=None):
        value = normalise_config(config)
        with self._transaction() as db:
            from .factory_flow import record_version
            record_version(db, project_id)
            from .factory_flow import validate_map
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='factory_controls'").fetchone():
                active = db.execute("""SELECT s.options FROM factory_controls c JOIN factory_settings s
                    ON s.project_id=c.project_id WHERE c.project_id=? AND c.started_at IS NOT NULL AND NOT c.paused""",
                    (project_id,)).fetchone()
                if active:
                    validate_map(json.loads(active[0]),value)
            self.write_project_workflow(db, project_id, value)
            records = []
            if prompts is not None:
                if not isinstance(prompts, list):
                    raise ValueError("Ожидается список инструкций проекта")
                for prompt in prompts:
                    if not isinstance(prompt, dict) or not all(isinstance(prompt.get(k),str) for k in ("phase","role","text")):
                        raise ValueError("Некорректная инструкция проекта")
                    records.append(self.write_prompt(db, project_id, prompt["phase"], prompt["role"], prompt["text"]))
            record_version(db, project_id)
        return value if prompts is None else dict(config=value, records=records)

    @staticmethod
    def write_project_workflow(db, project_id, value):
        db.execute("""INSERT INTO project_workflows VALUES(?,?)
                          ON CONFLICT(project_id) DO UPDATE SET config_json=excluded.config_json""",
                   (project_id, json.dumps(value, ensure_ascii=False, allow_nan=False)))

    def save_template(self, project_id, name, config):
        value = normalise_config(config)
        with self._transaction() as db:
            db.execute(
                """INSERT INTO templates(project_id, name, config_json) VALUES (?, ?, ?)
                   ON CONFLICT(project_id, name) DO UPDATE SET config_json=excluded.config_json""",
                (project_id, _name(name), json.dumps(value, ensure_ascii=False, allow_nan=False)),
            )
        return value

    def get_template(self, project_id, name):
        return self._read_config(
            "SELECT config_json FROM templates WHERE project_id=? AND name=?",
            (project_id, _name(name)),
        )

    def list_templates(self, project_id):
        with closing(self.store.connect()) as db:
            return [row["name"] for row in db.execute(
                "SELECT name FROM templates WHERE project_id=? ORDER BY name", (project_id,)
            )]

    def save_prompt(self, project_id, phase, role, text):
        with self._transaction() as db:
            from .factory_flow import record_version
            record_version(db, project_id)
            record = self.write_prompt(db, project_id, phase, role, text)
            record_version(db, project_id)
            return record

    @staticmethod
    def write_prompt(db, project_id, phase, role, text):
        _role(phase, role)
        if not isinstance(text, str) or not text.strip() or "\x00" in text:
            raise ValueError("Prompt must contain text")
        key = (project_id, phase, role)
        last = db.execute(
            """SELECT version, text FROM prompt_versions
               WHERE project_id=? AND phase=? AND role=? ORDER BY version DESC LIMIT 1""", key,
        ).fetchone()
        if last is not None and last["text"] == text:
            return dict(last)
        version = 1 if last is None else last["version"] + 1
        db.execute(
            """INSERT INTO prompt_versions(project_id, phase, role, version, text)
               VALUES (?, ?, ?, ?, ?)""", (*key, version, text),
        )
        return {"version": version, "text": text}

    def prompt_history(self, project_id, phase, role):
        _role(phase, role)
        with closing(self.store.connect()) as db:
            return [dict(row) for row in db.execute(
                """SELECT version, text FROM prompt_versions
                   WHERE project_id=? AND phase=? AND role=? AND text!='' ORDER BY version""",
                (project_id, phase, role),
            )]

    def prompt_snapshot(self, project_id, *, include_defaults=False):
        with closing(self.store.connect()) as db:
            snapshot = self.read_prompts(db, project_id)
        return effective_prompts(snapshot) if include_defaults else snapshot

    @staticmethod
    def read_prompts(db, project_id):
        snapshot = {}
        for row in db.execute(
            """SELECT p.phase, p.role, p.version, p.text FROM prompt_versions p
               JOIN (SELECT phase, role, MAX(version) version FROM prompt_versions
                     WHERE project_id=? GROUP BY phase, role) latest
               USING (phase, role, version) WHERE p.project_id=? AND p.text!=''""", (project_id, project_id),
        ):
            snapshot.setdefault(row["phase"], {})[row["role"]] = {
                "version": row["version"], "text": row["text"],
            }
        return snapshot
