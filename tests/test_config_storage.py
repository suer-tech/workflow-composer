import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from wf_composer.config import effective_phases, factory_preset, normalise_config
from wf_composer.projects import create_task, open_project
from wf_composer.pipeline import Engine
from wf_composer.settings import SettingsService
from wf_composer.store import Store


class SettingsStorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.path = root / "state.sqlite"
        self.store = Store(self.path)
        self.project = open_project(self.store, root / "first")["id"]
        self.other = open_project(self.store, root / "second")["id"]
        self.settings = SettingsService(self.store)

    def test_existing_prompt_history_migrates_and_run_selects_frozen_reviewer_versions(self):
        with closing(self.store.connect()) as db, db:
            db.execute("DROP TABLE prompt_versions")
            db.execute("""CREATE TABLE prompt_versions (
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                phase TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('executor','reviewer')),
                version INTEGER NOT NULL CHECK(version > 0), text TEXT NOT NULL,
                PRIMARY KEY(project_id, phase, role, version))""")
            db.executemany("INSERT INTO prompt_versions VALUES (?, 'plan', ?, ?, ?)", [
                (self.project, "reviewer", 1, "retired"), (self.project, "reviewer", 2, "general"),
                (self.project, "executor", 1, "make a plan"), (self.other, "reviewer", 1, "private"),
            ])
        settings = SettingsService(Store(self.path))
        for role, text in [("security", "retired security"), ("security", "security policy"),
                           ("correctness", "correctness policy")]:
            settings.save_prompt(self.project, "plan", f"reviewer:{role}", text)
        settings = SettingsService(Store(self.path))
        self.assertEqual(settings.prompt_history(self.project, "plan", "reviewer"),
                         [{"version": 1, "text": "retired"}, {"version": 2, "text": "general"}])
        self.assertEqual(settings.prompt_history(self.other, "plan", "reviewer"),
                         [{"version": 1, "text": "private"}])
        self.assertEqual(settings.prompt_snapshot(self.project)["plan"]["reviewer:security"],
                         {"version": 2, "text": "security policy"})

        instructions = []
        def runner(**kwargs):
            instructions.append(kwargs["prompt"].splitlines()[0])
            if len(instructions) == 1:
                settings.save_prompt(self.project, "plan", "reviewer:security", "new policy")
                text = "Steps to implement"
            else:
                text = '{"verdict":"pass"}'
            return dict(text=text, status="ok", session_id="s", input_tokens=1, output_tokens=1)

        task = create_task(self.store, self.project, "Create a plan")
        cfg = factory_preset("fast")
        for phase, data in cfg["phases"].items():
            data["enabled"] = phase == "plan"
        cfg["phases"]["plan"]["gate"].update(mode="agent", reviewers=["security", "correctness", "judge"])
        engine = Engine(self.store, runner=runner)
        with patch.object(engine, "_launch", engine._drive):
            run = engine.start(task["id"], cfg)
        self.assertEqual(engine.state(run)["status"], "done")
        self.assertEqual(instructions, ["make a plan", "security policy", "correctness policy", "general"])
        self.assertEqual(settings.prompt_snapshot(self.project)["plan"]["reviewer:security"]["version"], 3)

    def test_named_role_validation_matches_database_constraint(self):
        names = ["Lead QA", "lead qa", " Lead QA ", "Судья: интерфейс", "🔎", "é", "e\u0301", "\U0010ffff"]
        cfg = factory_preset("fast")
        gate = cfg["phases"]["plan"]["gate"]
        gate.update(reviewers=names, reviewer_models={name: "m" for name in names})
        self.assertEqual(normalise_config(cfg)["phases"]["plan"]["gate"], gate)
        for name in names:
            self.settings.save_prompt(self.project, "plan", "reviewer:" + name, name)
        self.assertEqual(self.settings.prompt_snapshot(self.project)["plan"],
                         {"reviewer:" + name: {"version": 1, "text": name} for name in names})
        for name in ("", " ", "\t\r", "\u2002\u001f", "x\x00y", "x\ud800y"):
            role = "reviewer:" + name
            with self.subTest(name=name):
                for field, invalid in (("reviewers", [name]), ("reviewer_models", {name: "m"})):
                    previous = gate[field]
                    gate[field] = invalid
                    with self.assertRaises(ValueError):
                        normalise_config(cfg)
                    gate[field] = previous
                with self.assertRaises(ValueError):
                    self.settings.save_prompt(self.project, "plan", role, "invalid")
                error = UnicodeEncodeError if "\ud800" in role else sqlite3.IntegrityError
                with closing(self.store.connect()) as db, db, self.assertRaises(error):
                    db.execute("INSERT INTO prompt_versions VALUES (?, 'plan', ?, 1, 'invalid')",
                               (self.project, role))

    def test_v2_upgrade_retains_named_history_and_project_isolation(self):
        with closing(self.store.connect()) as db, db:
            db.execute("DROP TABLE prompt_versions")
            db.execute("""CREATE TABLE prompt_versions (
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                phase TEXT NOT NULL, role TEXT NOT NULL CONSTRAINT valid_prompt_role_v2
                CHECK(role IN ('executor','reviewer') OR
                     (substr(role, 1, 9) = 'reviewer:' AND substr(role, 10, 1) GLOB '[a-z0-9]' AND
                      substr(role, -1) GLOB '[a-z0-9]' AND substr(role, 10) NOT GLOB '*[^a-z0-9_-]*'
                      AND instr(role, char(0)) = 0)),
                version INTEGER NOT NULL CHECK(version > 0), text TEXT NOT NULL,
                PRIMARY KEY(project_id, phase, role, version))""")
            for project in (self.project, self.other):
                for version in (1, 2):
                    db.execute("INSERT INTO prompt_versions VALUES (?, 'plan', 'reviewer:qa', ?, ?)",
                               (project, version, f"{project}/{version}"))
        settings = SettingsService(Store(self.path))
        for project in (self.project, self.other):
            settings.save_prompt(project, "plan", "reviewer:Lead QA", project)
            self.assertEqual(settings.prompt_history(project, "plan", "reviewer:qa"),
                             [{"version": v, "text": f"{project}/{v}"} for v in (1, 2)])
        reopened = SettingsService(Store(self.path))
        for project in (self.project, self.other):
            self.assertEqual(reopened.prompt_snapshot(project)["plan"]["reviewer:Lead QA"],
                             {"version": 1, "text": project})

    def test_graph_survives_restart_and_each_task_gets_its_own_copy(self):
        cfg = factory_preset("deep")
        cfg["phases"]["build"]["enabled"] = False
        cfg["phases"]["review"]["gate"].update(mode="hybrid", model="qa", max_retries=8)
        self.settings.save_template(self.project, "Рабочий", cfg)
        for project in (self.project, self.other):
            self.settings.save_template(project, "common", factory_preset("fast"))
        self.assertEqual(self.settings.list_templates(self.other), ["common"])
        restored = SettingsService(Store(self.path))
        template = restored.get_template(self.project, "Рабочий")
        self.assertEqual(template, cfg)
        tasks = [create_task(self.store, self.project, name)["id"] for name in ("one", "two")]
        for task in tasks:
            restored.save_workflow(task, template)
        template["phases"]["build"]["enabled"] = True
        restored.save_workflow(tasks[0], template)
        self.assertIn("review", effective_phases(restored.get_workflow(tasks[0])))
        self.assertIn("review", effective_phases(restored.get_workflow(tasks[1])))
        self.assertNotIn("verify", effective_phases(restored.get_workflow(tasks[1])))
        self.assertEqual(restored.get_workflow(tasks[1]), cfg)
        self.assertEqual(restored.get_template(self.project, "Рабочий"), cfg)
        with self.assertRaises(ValueError):
            restored.save_template(self.project, "Рабочий", {})
        self.assertEqual(restored.get_template(self.project, "Рабочий"), cfg)
        with self.assertRaises(KeyError):
            restored.get_template(self.other, "Рабочий")
        with self.assertRaises(sqlite3.IntegrityError):
            restored.save_workflow("unknown-task", cfg)

    def test_concurrent_prompt_versions_survive_restart_and_are_scoped(self):
        svc = self.settings
        def save(text):
            return svc.save_prompt(self.project, "plan", "reviewer", text)
        first = save("первая версия")
        self.assertEqual(first, save("первая версия"))
        svc.save_prompt(self.project, "plan", "executor", "executor")
        svc.save_prompt(self.other, "plan", "reviewer", "other")
        snap = svc.prompt_snapshot(self.project)
        with ThreadPoolExecutor(max_workers=6) as pool:
            versions = list(pool.map(save, [f"instruction {i}" for i in range(10)]))
        self.assertEqual(sorted(v["version"] for v in versions), list(range(2, 12)))
        recovered = SettingsService(Store(self.path))
        history = recovered.prompt_history(self.project, "plan", "reviewer")
        self.assertEqual(len(history), 11)
        self.assertEqual(history[0], snap["plan"]["reviewer"])
        self.assertEqual(recovered.prompt_snapshot(self.project)["plan"]["reviewer"], history[-1])
        self.assertEqual(snap["plan"]["executor"]["text"], "executor")
        self.assertEqual(recovered.prompt_snapshot(self.other)["plan"]["reviewer"]["text"], "other")
        self.assertEqual(recovered.prompt_history(self.project, "build", "reviewer"), [])
        for phase, role, text in [("none", "executor", "x"), ("plan", "agent", "x"),
                                  ("plan", "reviewer", "  ")]:
            with self.assertRaises(ValueError):
                svc.save_prompt(self.project, phase, role, text)
