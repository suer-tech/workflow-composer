import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from wf_composer.analytics import AnalyticsService
from wf_composer.codex import _parse
from wf_composer.engine_storage import SCHEMA
from wf_composer.pipeline import Engine
from wf_composer.phase_delivery import report
from wf_composer.store import Store


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = Store(Path(temporary.name) / "db.sqlite")
        self.service = AnalyticsService(self.store)
        with self.store.transaction() as con:
            for stmt in SCHEMA:
                con.execute(stmt)
            for project, zone in [("A", "Asia/Yekaterinburg"), ("B", "America/New_York")]:
                con.execute("INSERT INTO projects(id,name,path,key,timezone) VALUES(?,?,?,?,?)",
                            (project, project, project, project, zone))
                task = project + "1"
                con.execute("INSERT INTO tasks(id,project_id,prompt,number,slug) VALUES(?,?,?,1,?)",
                            (task, project, task, task))
                con.execute("""INSERT INTO runs(run_id,task_id,project_id,workspace,status,revision,
                    config_json,state_json,created_at,updated_at) VALUES(?,?,?,'w','done',0,'{}','{}','','')""",
                            ("run" + project, task, project))

    def call(self, identifier, incoming, outgoing, *, hits=None, story=None, role="executor",
             phase="build", model="m", project="A", end="2026-01-01T10:00:00Z", status="ok"):
        with self.store.transaction() as con:
            con.execute("""INSERT INTO calls(call_id,run_id,task_id,project_id,story_id,role,phase,
                model,input_tokens,output_tokens,cached_input_tokens,finished_at,status,started_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (identifier, "run" + project, project + "1", project, story, role, phase,
                         model, incoming, outgoing, hits, end, status, "2025-12-01T10:00:00Z"))

    def test_returns_count_only_backward_transitions_in_project_local_dates(self):
        with self.store.transaction() as con:
            def transition(project, origin, target, story, next_story):
                con.executemany("""INSERT INTO events(run_id,task_id,phase,story_id,kind,payload,created_at)
                    VALUES (?,?,?,?,?,'{}','2026-03-31T20:01:00Z')""", [
                        ("run" + project, project + "1", origin, story, "phase_completed"),
                        ("run" + project, project + "1", target, next_story, "transition"),
                    ])
            transition("A", "verify", "build", "S1", "S1")
            transition("A", "review", "review", "S1", "S1")
            transition("A", "review", "build", "S1", "S2")
            transition("A", "review", "architect", "S2", "S2")
            transition("A", "approve", "enrich", None, "S1")
            transition("A", "approve", "complete", None, None)
            transition("B", "verify", "build", "S1", "S1")
        for scope in ({"project_id": "A"}, {"task_id": "A1"}, {"run_id": "runA"}):
            report = self.service.summary(**scope, start="2026-04-01", include_returns=True)
            self.assertEqual(report["returns"], dict(verify=1, review=1, approve=1))
            self.assertEqual(report["total"]["calls"], 0)
        report = self.service.summary(end="2026-04-01", include_returns=True)
        self.assertEqual(report["returns"], dict(verify=1, review=0, approve=0))
        self.assertNotIn("returns", self.service.summary())

    def test_scopes_and_replay(self):
        self.call("shared", 10, 4, phase="enrich")
        self.call("first", 3, 1, story="one")
        self.call("retry", 3, 1, story="one")
        self.call("review", 9, 3, story="one", role="reviewer")
        self.call("next", 5, 2, story="two")
        self.call("other", 99, 55, story="one", project="B")
        self.call("pending", None, None, end=None)
        before = self.service.summary(group_by="story")
        self.assertEqual([(i["task_id"], i["key"], i["input_tokens"], i["output_tokens"])
                          for i in before["groups"]],
                         [("A1", None, 10, 4), ("A1", "one", 15, 5), ("A1", "two", 5, 2),
                          ("B1", "one", 99, 55)])
        with self.assertRaises(sqlite3.IntegrityError):
            self.call("review", 9, 3, story="one", role="reviewer")
        self.assertEqual(self.service.summary(group_by="story"), before)
        self.assertEqual([i["input_tokens"] for i in self.service.summary(group_by="project")["groups"]],
                         [30, 99])
        agents = self.service.summary(task_id="A1", story_id="one", group_by="agent")
        self.assertEqual([(i["key"], i["input_tokens"], i["output_tokens"]) for i in agents["groups"]],
                         [("executor", 6, 2), ("reviewer", 9, 3)])
        self.assertEqual(self.service.summary(group_by="task", project_id="B")["total"]["calls"], 1)

    def test_named_reviewers_and_legacy_agent_filter(self):
        for identifier, count in (("sec", 9), ("correct", 3), ("old", 2)):
            self.call(identifier, count, 1, story="one", role="reviewer")
        with self.store.transaction() as con:
            self.assertNotIn("agent", [r["name"] for r in con.execute("PRAGMA table_info(calls)")])
        Engine(self.store)
        Engine(self.store)
        with self.store.transaction() as con:
            con.execute("UPDATE calls SET agent='Security' WHERE call_id='sec'")
            con.execute("UPDATE calls SET agent='Correctness' WHERE call_id='correct'")
        groups = self.service.summary(group_by="agent")["groups"]
        self.assertEqual([(r["key"], r["input_tokens"]) for r in groups],
                         [("Correctness", 3), ("Security", 9), ("reviewer", 2)])
        self.assertEqual(self.service.summary(agent="Security")["total"]["input_tokens"], 9)
        self.assertEqual(self.service.summary(agent="reviewer")["total"]["calls"], 1)
        with self.store.transaction() as con:
            con.execute("ALTER TABLE calls DROP COLUMN agent")
        self.assertEqual(self.service.summary(agent="reviewer")["total"]["input_tokens"], 14)
        self.assertEqual(self.service.summary(agent="Security")["total"]["calls"], 0)

    def test_codex_model_comes_from_turn_metadata(self):
        unknown = _parse('{"type":"turn.completed"}', "", 0, None)
        self.assertIsNone(unknown["model"])
        known = _parse('{"type":"turn.completed","model":"metered"}', "", 0, None)
        self.assertEqual(known["model"], "metered")

    def test_tariff_history_and_unknowns(self):
        self.service.add_tariff("m", "2026-01-01", "1", "2")
        self.service.add_tariff("m", "2026-01-02T03:00:00+03:00", "2", "4")
        self.call("before", 1000, 500, end="2026-01-01T23:59:59.999999Z")
        self.call("at", 1000, 500, end="2026-01-02T00:00:00Z")
        self.call("other", 12, 8, model="unpriced")
        self.call("early", 0, 0, end="2025-12-31T23:59:59Z", project="B")
        result = self.service.summary(project_id="A", group_by="model")
        priced, unpriced = result["groups"]
        self.assertTrue(priced["cost_complete"])
        self.assertFalse(unpriced["cost_complete"])
        self.assertFalse(result["total"]["cost_complete"])
        self.assertEqual(result["total"]["input_tokens"], 2012)
        self.assertEqual(result["total"]["output_tokens"], 1008)
        self.assertEqual(Decimal(result["total"]["known_cost_usd"]), 6)
        self.assertFalse(self.service.summary(project_id="B")["total"]["cost_complete"])

    def test_cached_input_precision_and_partial_prices(self):
        self.service.add_tariff("m", "2025-01-01", "1.20", ".23", cached_input_usd_per_1k=".0123")
        self.call("split", 13, 9, hits=6)
        self.call("unknown-cache", 17, 7, phase="verify", status="failed")
        self.call("unknown-input", None, 2, hits=6, phase="review", status="failed")
        self.call("unknown-output", 0, None, phase="plan")
        result = self.service.summary()
        groups = {r["key"]: r for r in result["groups"]}
        self.assertEqual(Decimal(groups["build"]["known_cost_usd"]), Decimal(".0105438"))
        self.assertTrue(groups["build"]["cost_complete"])
        self.assertFalse(groups["verify"]["cost_complete"])
        self.assertEqual(Decimal(groups["verify"]["known_cost_usd"]), Decimal(".00161"))
        self.assertFalse(groups["review"]["cost_complete"])
        self.assertEqual(Decimal(groups["review"]["known_cost_usd"]), Decimal(".0005338"))
        self.assertEqual(result["total"]["unknown_input_calls"], 1)
        self.assertEqual(result["total"]["unknown_output_calls"], 1)
        self.assertEqual(result["total"]["input_tokens"], 30)
        self.assertEqual(Decimal(result["total"]["known_cost_usd"]), Decimal(".0126876"))

    def test_only_enrich_and_plan_reconcile_with_journal(self):
        self.service.add_tariff("m", "2020-01-01", 1, 2)
        self.call("e", 7, 2, phase="enrich")
        self.call("p", 11, 4, phase="plan")
        result = self.service.summary(run_id="runA")
        self.assertEqual([i["key"] for i in result["groups"]], ["enrich", "plan"])
        self.assertEqual(result["total"], self.service.summary(project_id="A")["total"])
        self.assertEqual(result["total"]["input_tokens"], 18)
        self.assertEqual(result["total"]["output_tokens"], 6)
        self.assertEqual(Decimal(result["total"]["known_cost_usd"]), Decimal(".030"))
        for key in ["input_tokens", "output_tokens", "known_cost_usd", "calls"]:
            self.assertEqual(sum(Decimal(i[key]) for i in result["groups"]), Decimal(result["total"][key]))

        path = self.store.db_path.parent / "summary_report.md"
        context = SimpleNamespace(engine=SimpleNamespace(store=self.store), run_id="runA",
                                  state={}, task={"id": "A1"},
                                  artifact=lambda name, body: (path.parent / name).write_text(body, encoding="utf-8"))
        report(context)
        markdown = path.read_text(encoding="utf-8")
        self.assertIn("| enrich | 1 | 7 | 2 | 0.011 |", markdown)
        self.assertIn("| plan | 1 | 11 | 4 | 0.019 |", markdown)
        self.assertIn("| Итого | 2 | 18 | 6 | 0.030 |", markdown)

    def test_week_month_and_local_midnight(self):
        self.call("sun", 2, 1, end="2026-05-31T18:59:59Z")
        self.call("mon", 7, 3, end="2026-05-31T19:00:00Z")
        for period, expected in [("day", ["2026-05-31", "2026-06-01"]),
                                 ("week", ["2026-05-25", "2026-06-01"]),
                                 ("month", ["2026-05", "2026-06"])]:
            with self.subTest(period=period):
                groups = self.service.summary(group_by="period", period=period)["groups"]
                self.assertEqual([r["key"] for r in groups], expected)
        self.assertEqual(self.service.summary(start="2026-06-01", end="2026-06-02")["total"]["calls"], 1)

    def test_fall_back_fold_and_spring_forward(self):
        for index, end in enumerate(["2026-11-01T05:30:00Z", "2026-11-01T06:30:00Z",
                                     "2026-03-08T06:59:59Z", "2026-03-08T07:00:00Z"]):
            self.call(str(index), 3, 1, project="B", end=end)
        groups = self.service.summary(group_by="period")["groups"]
        self.assertEqual([(r["key"], r["calls"]) for r in groups],
                         [("2026-03-08", 2), ("2026-11-01", 2)])

    def test_system_zone_and_same_instant_across_projects(self):
        stamp = "2026-06-01T01:00:00Z"
        self.call("aa", 1, 1, end=stamp)
        self.call("bb", 1, 1, project="B", end=stamp)
        self.assertEqual([r["key"] for r in self.service.summary(group_by="period")["groups"]],
                         ["2026-05-31", "2026-06-01"])
        with self.store.transaction() as con:
            con.execute("UPDATE projects SET timezone='' WHERE id='A'")
        expected = datetime.fromisoformat(stamp).astimezone().date().isoformat()
        result = self.service.summary(project_id="A", group_by="period")
        self.assertEqual(result["groups"][0]["key"], expected)

    def test_fresh_database(self):
        with tempfile.TemporaryDirectory() as directory:
            result = AnalyticsService(Store(Path(directory) / "empty.db")).summary()
        self.assertFalse(result["groups"])
        self.assertEqual(result["total"]["calls"], 0)
        self.assertTrue(result["total"]["cost_complete"])

    def test_tariff_replay_and_massive_rates(self):
        def repeat(_):
            self.service.add_tariff("m", "2026-01-01", "1.23", "0.5")
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(repeat, range(8)))
        self.service.add_tariff("m", "2026-01-01", "1.230", ".50")
        with self.assertRaises(ValueError):
            self.service.add_tariff("m", "2026-01-01", "2", "5")
        for bad in ["1e999999999", "Infinity", "NaN", -1, True]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.service.add_tariff("x", "2026-01-01", bad, 1)
        self.service.add_tariff("x", "2026-01-01", "123456789012.123456789012345678", 0)
        self.call("big", 9223372036854775807, 0, model="x")
        scaled = 9223372036854775807 * 123456789012123456789012345678
        whole, fraction = divmod(scaled, 10**21)
        self.assertEqual(self.service.summary()["total"]["known_cost_usd"], f"{whole}.{fraction:021d}")


if __name__ == "__main__":
    unittest.main()
