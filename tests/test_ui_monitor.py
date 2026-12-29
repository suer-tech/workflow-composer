"""Chrome regressions for run monitoring through the normal localhost application."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.sync_api import expect, sync_playwright

from wf_composer import git_ops, projects
from wf_composer.config import factory_preset
from wf_composer.engine_storage import dump, now
from wf_composer.server import create_server


class MonitorBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        driver = sync_playwright().start()
        cls.addClassCleanup(driver.stop)
        cls.browser = driver.chromium.launch(channel="chrome", headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.server = create_server(root / "state", port=0)
        self.addCleanup(self.server.server_close)
        worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(self.server.shutdown)
        self.store = self.server.app.store
        self.project = projects.open_project(self.store, root / "repo", key="MON")
        self.task = projects.create_task(self.store, self.project["id"], "Разобрать <script> как текст")
        self.page = self.browser.new_page(viewport={"width": 1140, "height": 850})
        self.addCleanup(self.page.close)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))

    def visit(self, view):
        fragment = urlencode({"p": self.project["id"], "v": view, "t": self.task["id"]})
        self.page.goto(self.server.origin + "/#" + fragment)

    def seed_waiting_run(self, decision=None, phase="enrich"):
        decision = decision or {"decision_id": "d", "revision": 1, "kind": "brief_answer",
                    "prompt": "Какой результат ожидается?", "actions": ["answer"], "details": {}}
        state = {"decision": decision, "stories": [], "artifacts": {},
                 "status": "waiting", "task": self.task}
        stamp = now()
        with self.store.transaction() as con:
            con.execute("""INSERT INTO runs (run_id,task_id,project_id,workspace,phase,status,revision,
                        config_json,state_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                        ("r", self.task["id"], self.project["id"], self.project["path"], phase, "waiting",
                         1, dump(factory_preset("fast")), dump(state), stamp, stamp))
            for story, action, status in [("S1", "click", "running"), ("S2", "read", "ok")]:
                con.execute("""INSERT INTO browser_actions (run_id,story_id,action_id,action_json,status)
                            VALUES ('r',?,?,?,?)""", (story, "same-local-id", dump({"op": action}), status))

    def test_approve_shows_judges_before_the_single_human_decision(self):
        self.seed_waiting_run({"decision_id": "d", "revision": 1, "kind": "approve",
                               "prompt": "Approve?", "actions": ["accept", "rework"],
                               "details": {"recommendations": [
                                   {"reviewer": "QA", "model": "model-a", "verdict": "pass", "feedback": "Ready"},
                                   {"reviewer": "Lead", "model": "model-b", "verdict": "reject", "feedback": "Missing case"}
                               ]}}, phase="approve")
        self.visit("monitor")
        for _ in range(2):
            expect(self.page.get_by_text("QA · model-a · Pass · Ready", exact=True)).to_be_visible()
            expect(self.page.get_by_text("Lead · model-b · Reject · Missing case", exact=True)).to_be_visible()
            expect(self.page.get_by_role("button", name="Подтвердить решение")).to_have_count(1)
            self.page.reload()

    def test_run_map_preserves_accepted_epic_during_plan_and_human_gate(self):
        engine = self.server.app.engine
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def plan(**kwargs):
            started.set()
            release.wait(25)
            return dict(status="ok", text="Ready", session_id="test")
        engine.runner = plan
        config = factory_preset("fast")
        for key, phase in config["phases"].items():
            phase["enabled"] = key == "plan"
        config["phases"]["plan"]["gate"]["mode"] = "human"
        config["phases"]["plan"]["settings"]["decomposition_mode"] = "auto"
        tree = [dict(id="E1",title="Import",description="Before edit",stories=[
            dict(id="S1",title="File",description="Select CSV"),dict(id="S2",title="Format")])]
        saved = engine.hierarchy.accept(self.task["id"],tree,revision=0)
        run = engine.start(self.task["id"],config)
        self.assertTrue(started.wait(5))
        self.visit("monitor")
        markers = self.page.locator(".mon-graph .run-marker")
        expect(markers).to_have_text(["E1","S1","E1","S2"])
        expect(self.page.locator('[data-for-step="engine"] .run-marker')).to_have_count(4)
        tree[0]["description"]="Later edit"
        engine.hierarchy.save(self.task["id"],tree,revision=saved["revision"])
        release.set()
        expect(self.page.locator('[data-for-step="human"] .run-marker[data-status=waiting]')).to_have_count(4,timeout=9000)
        self.page.reload()
        markers.first.hover()
        expect(self.page.get_by_role("tooltip")).to_contain_text("Before edit")
        self.assertEqual(engine.state(run)["map_progress"]["epics"][0]["story_ids"],["S1","S2"])
        self.assertEqual(self.errors, [])

    def test_plan_manual_editor_reloads_draft_and_approves_in_run(self):
        engine = self.server.app.engine
        engine.runner = lambda **kwargs: dict(status="ok", text="Plan", session_id="test")
        config = factory_preset("fast")
        for phase, settings in config["phases"].items():
            settings["enabled"] = phase == "plan"
        self.server.app.settings.save_workflow(self.task["id"], config)
        self.visit("graph")
        page = self.page
        page.locator('[data-phase="plan"] .phase-title').click()
        step = page.locator('[data-lane=plan] [data-step=decomposition_mode]')
        step.locator("summary").click()
        step.get_by_label("Декомпозиция", exact=True).select_option("manual")
        page.locator(".phase-close").click()
        page.get_by_role("button", name="Запустить задачу").click()
        page.get_by_role("dialog").get_by_role("button", name="Запустить", exact=True).click()
        decision = page.locator(".mon-decisions")
        confirm = decision.get_by_role("button", name="Утвердить и продолжить Plan")
        confirm.click()
        expect(decision).to_contain_text("Добавьте хотя бы одну Story")
        decision.get_by_role("button", name="Добавить Epic").click()
        decision.get_by_label("ID Epic").fill("E1")
        decision.get_by_label("Название Epic").fill("Импорт")
        decision.get_by_role("button", name="Добавить Story").click()
        decision.get_by_label("ID Story").fill("S1")
        decision.get_by_label("Название Story").fill("Загрузить файл")
        decision.get_by_role("button", name="Сохранить черновик").click()
        expect(decision).to_contain_text("Черновик сохранён.")
        page.reload()
        expect(decision.get_by_label("Название Story")).to_have_value("Загрузить файл")
        self.visit("tasks")
        page.get_by_role("button", name="Детали задачи", exact=True).click()
        page.get_by_role("button", name="Редактор и утверждение").click()
        expect(decision.get_by_label("Название Story")).to_have_value("Загрузить файл")
        confirm.click()
        expect(page.locator(".run-indicator")).to_have_text("Завершён", timeout=10000)
        run = page.evaluate("new URLSearchParams(location.hash.slice(1)).get('r')")
        self.assertEqual([s["id"] for s in engine.state(run)["stories"]], ["S1"])
        self.assertEqual(engine.state(run)["map_progress"]["epics"][0]["story_ids"],["S1"])
        self.assertEqual(self.errors, [])

    def test_running_browser_row_is_replaced_and_story_survives_reload(self):
        self.seed_waiting_run()
        self.visit("monitor")
        self.page.get_by_role("button", name="Logs", exact=True).click()
        self.page.get_by_role("tab", name="Browser", exact=True).click()
        feed = self.page.locator(".mon-feed")
        expect(feed.locator("li")).to_have_count(2)
        self.page.get_by_label("Story", exact=True).select_option("S1")
        expect(feed).to_contain_text("Действие выполняется")
        answer = self.page.get_by_label("Ответ", exact=True)
        answer.fill("<img> сохранённый ввод")
        with self.store.transaction() as con:
            con.execute("""UPDATE browser_actions SET status='error',error='Селектор недоступен'
                        WHERE story_id='S1'""")
        expect(feed).to_contain_text("Селектор недоступен", timeout=9000)
        expect(feed).to_contain_text("Кадр отсутствует")
        expect(feed.locator("li")).to_have_count(1)
        expect(answer).to_have_value("<img> сохранённый ввод")
        self.page.reload()
        expect(feed.locator("li")).to_have_count(1)
        expect(feed).to_contain_text("click")
        expect(feed).not_to_contain_text("read")
        self.assertEqual(self.errors, [])

    def test_board_bookmark_shows_waiting_task_and_missing_run_worktree(self):
        self.seed_waiting_run()
        self.visit("board")
        waiting = self.page.locator(".project-task-select[aria-pressed=true]")
        expect(waiting).to_contain_text(self.task["id"])
        expect(waiting).to_contain_text("Ожидает решения")
        self.assertEqual(parse_qs(urlsplit(self.page.url).fragment)["v"], ["tasks"])
        self.page.get_by_role("button", name="Открыть пульт").click()
        self.page.get_by_role("button", name="Logs", exact=True).click()
        self.page.get_by_role("tab", name="Diff", exact=True).click()
        expect(self.page.get_by_text("Для этой задачи рабочее дерево недоступно.")).to_be_visible()
        self.assertEqual(self.errors, [])

    def test_long_feed_advances_past_earlier_running_action(self):
        self.seed_waiting_run()
        with self.store.transaction() as con:
            con.executemany("""INSERT INTO browser_actions (run_id,story_id,action_id,action_json,status)
                            VALUES ('r','S3',?,?,'ok')""",
                            [(str(i), dump({"op": "read"})) for i in range(105)])
        self.visit("monitor")
        self.page.get_by_role("button", name="Logs", exact=True).click()
        self.page.get_by_role("tab", name="Browser", exact=True).click()
        feed = self.page.locator(".mon-feed")
        expect(feed.locator("li")).to_have_count(107, timeout=10000)
        with self.store.transaction() as con:
            con.execute("UPDATE browser_actions SET status='error',error='Прервано' WHERE story_id='S1'")
        expect(feed).to_contain_text("Прервано", timeout=10000)
        expect(feed.locator("li")).to_have_count(107)

    def test_command_inspector_shares_story_selection_and_scopes_diff_to_run(self):
        self.seed_waiting_run()
        with self.store.transaction() as con:
            state = json.loads(con.execute("SELECT state_json FROM runs WHERE run_id='r'").fetchone()[0])
            state["stories"] = [{"id": s, "title": "Работа " + s} for s in ("S1", "S2")]
            con.execute("UPDATE runs SET state_json=?,story_id='S1' WHERE run_id='r'", (dump(state),))
            con.executemany("""INSERT INTO events(run_id,story_id,phase,kind,payload,created_at)
                VALUES ('r',?,'build','phase_started','{}',?)""", [(s, now()) for s in ("S1", "S2")])
            con.executemany("""INSERT INTO events(run_id,story_id,phase,kind,payload,created_at)
                VALUES ('r','S2','build',?,?,?)""", [
                    ("agent_message", dump({"text":"Проверяю <script> как текст"}), now()),
                    ("command_started", dump({"command":"python -m pytest"}), now()),
                    ("command_finished", dump({"command":"python -m pytest", "output":"7 passed\n", "exit_code":0}), now()),
                ])
        binding = git_ops.prepare_worktree(self.store, self.task["id"], init_git=True,
                                           allow_empty_commit=True, run_id="r")
        (Path(binding["worktree"]) / "result.txt").write_text("shared task change\n", encoding="utf-8")
        self.visit("monitor")
        page = self.page
        step = page.locator('[data-lane="enrich"] .workflow-steps > li').first
        expect(step).to_be_visible()
        page.get_by_role("button", name="Свернуть шаги").click()
        expect(step).to_be_hidden()
        page.get_by_role("button", name="Развернуть шаги").click()
        expect(step).to_be_visible()
        page.get_by_role("button",name="К решению · Enrich").click()
        expect(page.locator(".mon-decisions :focus")).to_have_count(1)
        page.get_by_role("button", name="Logs", exact=True).click()
        expect(page.locator(".mon-graph")).to_be_hidden()
        stories = page.locator("[data-command-zone=stories]")
        expect(stories).to_contain_text(binding["branch"])
        stories.locator("[data-story=S1]").click()
        stories.locator("[data-story=S1]").press("j")
        expect(stories.locator("[data-story=S2]")).to_have_attribute("aria-pressed","true")
        expect(page.locator(".mon-list li")).to_have_count(4)
        expect(page.locator(".mon-list")).to_contain_text("Проверяю <script> как текст")
        expect(page.locator(".mon-list .mon-log-entry pre")).to_have_text("7 passed\n")
        expect(page.locator(".mon-list .mon-exit")).to_have_text("exit 0")
        event_details = page.locator(".mon-list details").first
        event_details.locator("summary").click()
        with self.store.transaction() as con:
            con.execute("""INSERT INTO events(run_id,story_id,phase,kind,payload,created_at)
                VALUES ('r','S2','build','agent_message',?,?)""",(dump({"text":"Обновление журнала"}),now()))
        expect(page.locator(".mon-list")).to_contain_text("Обновление журнала",timeout=8000)
        expect(event_details).to_have_attribute("open","")
        page.get_by_role("tab", name="Browser", exact=True).click()
        expect(page.locator(".mon-feed")).to_be_visible()
        expect(page.locator(".mon-feed")).to_contain_text("read")
        page.reload()
        expect(page.get_by_role("tab", name="Browser", exact=True)).to_have_attribute("aria-selected","true")
        expect(stories.locator("[data-story=S2]")).to_have_attribute("aria-pressed","true")
        page.get_by_role("tab",name="Diff",exact=True).click()
        expect(page.locator(".mon-command-diff")).to_contain_text("Рабочее дерево задачи")
        expect(page.locator(".mon-command-diff pre")).to_contain_text("+shared task change")
        page.locator(".desktop-tab[data-view=graph]").click()
        page.get_by_role("button",name="Открыть настройки Plan",exact=True).click()
        expect(page.get_by_role("tab",name="Phase Config")).to_have_count(0)
        expect(page.locator("[data-command-panel=diff]")).to_have_attribute("aria-selected","true")
        pane = page.locator("[data-lane=plan][data-editing]")
        expect(pane.get_by_role("switch")).to_be_disabled()
        expect(pane.get_by_label("Модель исполнителя")).to_be_disabled()
        page.locator(".phase-close").click()
        expect(page.get_by_role("button",name="Подтвердить решение")).to_have_count(1)
        self.assertEqual(self.errors, [])

    def test_hierarchy_draft_reopens_then_accepts(self):
        self.visit("hierarchy")
        self.page.get_by_role("button", name="Добавить Epic").click()
        self.page.get_by_label("ID Epic", exact=True).fill("E1")
        self.page.get_by_label("Название Epic").fill("Разбор")
        self.page.get_by_role("button", name="Добавить Story").click()
        self.page.get_by_label("ID Story", exact=True).fill("S1")
        self.page.get_by_label("Название Story").fill("<b>Первая</b>")
        self.page.get_by_role("button", name="Сохранить черновик").click()
        expect(self.page.get_by_text("Черновик сохранён.")).to_be_visible()
        self.page.reload()
        expect(self.page.get_by_label("Название Story")).to_have_value("<b>Первая</b>")
        self.page.get_by_role("button", name="Принять иерархию").click()
        expect(self.page.get_by_text("Иерархия принята.")).to_be_visible()
        tree = self.server.app.engine.hierarchy.get(self.task["id"])
        self.assertIsNone(tree["draft"])
        self.assertEqual(tree["accepted"][0]["stories"][0]["id"], "S1")
        self.assertEqual(self.errors, [])

    def test_project_switch_and_worktree_file_diff(self):
        self.seed_waiting_run()
        other = projects.open_project(self.store, Path(self.project["path"]).parent / "other", key="OTHER")
        second = projects.create_task(self.store, other["id"], "Отдельный проект")
        binding = git_ops.prepare_worktree(self.store, self.task["id"], init_git=True,
                                           allow_empty_commit=True, run_id="r")
        folder = Path(binding["worktree"]) / "lib"
        folder.mkdir()
        (folder / "main.txt").write_text("new line\n", encoding="utf-8")
        self.visit("board")
        self.page.locator(f'#project-tree .side-task[data-id="{second["id"]}"]').click()
        expect(self.page.locator(".project-task-select")).to_have_count(1)
        expect(self.page.locator(".project-task-select")).to_contain_text(second["id"])
        self.page.locator(f'#project-tree .side-task[data-id="{self.task["id"]}"]').click()
        self.page.get_by_role("button", name="Открыть пульт").click()
        self.page.get_by_role("button", name="Logs", exact=True).click()
        self.page.get_by_role("tab", name="Diff", exact=True).click()
        output = self.page.get_by_role("tabpanel", name="Diff").locator(".mon-output pre")
        expect(output).to_contain_text("+new line")
        self.page.get_by_text("lib/", exact=True).click()
        self.page.get_by_role("button", name="main.txt", exact=True).click()
        expect(output).to_have_text("new line\n")
        self.page.get_by_role("button", name="Изменения файла lib/main.txt").click()
        expect(output).to_contain_text("+new line")
        self.assertEqual(self.errors, [])

    def test_tabs_fetch_only_visible_data_and_page_long_logs(self):
        self.seed_waiting_run()
        with self.store.transaction() as con:
            con.executemany("""INSERT INTO events(run_id,phase,kind,payload,created_at)
                VALUES ('r',?,'agent_message',?,?)""", [
                    ("plan" if i == 0 else "build", dump({"text": f"Строка {i}"}), now())
                    for i in range(1001)])
        page = self.page
        requested = []
        page.on("request", lambda request: requested.append(request.url))
        with page.expect_response("**/events?scope=map*"):
            self.visit("graph")
        expect(page.locator(".mon-graph")).to_be_visible()
        expect(page.locator(".mon-command-workspace")).to_be_hidden()
        expect(page.locator(".run-reports")).to_be_hidden()
        expect(page.locator(".mon-trace")).to_have_count(0)
        page.get_by_role("button", name="Results", exact=True).click()
        expect(page.locator(".run-reports")).to_be_visible()
        self.assertFalse(any("/events?after=" in url or "/browser?" in url for url in requested))
        page.get_by_role("button", name="Logs", exact=True).click()
        events = page.locator(".mon-list")
        expect(events).to_contain_text("Строка 1000")
        self.assertLessEqual(events.locator(":scope > li").count(), 150)
        page.get_by_role("button", name="Предыдущие события").click()
        expect(events).to_contain_text("Строка 899")
        page.get_by_label("Фаза журнала").select_option("plan")
        expect(events).to_contain_text("Строка 0")
        page.locator(".desktop-tab[data-view=graph]").click()
        expect(events).to_be_hidden()
        page.get_by_role("button", name="Logs", exact=True).click()
        expect(page.get_by_label("Фаза журнала")).to_have_value("plan")
        self.assertEqual(sum("/events?after=0" in url for url in requested), 1)
        self.assertEqual(self.errors, [])

    def test_selected_story_map_follows_draft_and_measurements(self):
        self.seed_waiting_run()
        self.visit("monitor")
        observed = self.page.evaluate("""async () => {
            const {runReports}=await import('/run-reports.js');
            let body="initial", calls=0;
            const ctx={demo:true,api:async()=>{calls++;return {content:body}}};
            const reports=runReports(ctx,"/mock",()=>true);
            const file={name:"test_paths.md",story_id:"S1",path:"a",version:"0"};
            const update=async()=>{
                reports.update({artifacts:[file,{...file,story_id:"S2",path:"b"}],status:"running"});
                await Promise.resolve();
            };
            await update();
            reports.section.querySelector('[data-path="a"]').click();
            await Promise.resolve();
            const seen=()=>reports.section.querySelector(".mon-output pre").textContent;
            const values=[seen()];
            file.path="new";body="draft";await update();values.push(seen());
            file.version="1";body="measured";await update();values.push(seen());
            await update();
            return [values,calls];
        }""")
        self.assertEqual(observed, [["initial", "draft", "measured"], 3])

    def test_artifacts_report_and_mobile_monitor(self):
        self.seed_waiting_run()
        workspace = Path(self.project["path"])
        folder = workspace / ".wf-composer" / "runs" / "r"
        folder.mkdir(parents=True, exist_ok=True)
        files = {}
        for name, body in [("plan.md", "План <script>"), ("summary_report.md", "Итоги выполнения"),
                           ("test_paths.md", "flowchart TD\nA --> B"), ("branch-report.json", "{}")]:
            (folder / name).write_text(body, encoding="utf-8")
            files[name] = (folder / name).relative_to(workspace).as_posix()
        with self.store.transaction() as con:
            state = json.loads(con.execute("SELECT state_json FROM runs WHERE run_id='r'").fetchone()[0])
            state["artifacts"] = {"": files}
            con.execute("UPDATE runs SET state_json=? WHERE run_id='r'", (dump(state),))
        for width, height in [(1366, 768), (390, 844)]:
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": height})
                self.visit("monitor")
                self.page.get_by_role("button", name="Results", exact=True).click()
                expect(self.page.locator(".mon-command-workspace")).to_be_hidden()
                self.page.get_by_role("button", name="Карта ветвлений", exact=True).click()
                expect(self.page.locator(".mon-output")).to_contain_text("A --> B")
                expect(self.page.get_by_role("button", name="Замеры pytest", exact=True)).to_be_visible()
                expect(self.page.locator(".mon-graph")).to_be_hidden()
                self.page.get_by_role("button", name="plan.md", exact=True).click()
                expect(self.page.locator(".mon-output pre")).to_have_text("План <script>")
                self.page.get_by_role("button", name="Открыть отчёт").click()
                expect(self.page.locator(".mon-report")).to_have_text("Итоги выполнения")
                self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), width)
        self.assertEqual(self.errors, [])

    def test_tariff_recalculates_analytics_and_validates_interval(self):
        self.seed_waiting_run()
        with self.store.transaction() as con:
            con.execute("""INSERT INTO calls(call_id,run_id,task_id,project_id,phase,role,model,
                        input_tokens,output_tokens,finished_at) VALUES ('c','r',?,?,'enrich','writer',
                        'sample',1000,500,'2026-03-16T00:00:00Z')""", (self.task["id"], self.project["id"]))
        self.visit("analytics")
        by = self.page.get_by_label("Группировка")
        by.select_option("model")
        row = self.page.locator("tbody tr").filter(has_text="sample")
        expect(row).to_contain_text("неполная стоимость")
        self.page.get_by_text("Тарифы моделей", exact=True).click()
        self.page.get_by_label("Название модели").fill("sample")
        self.page.get_by_label("Действует с (UTC)").fill("2026-03-01")
        self.page.get_by_label("Ввод, USD за 1000", exact=True).fill("0.5")
        self.page.get_by_label("Вывод, USD за 1000", exact=True).fill("2")
        self.page.get_by_role("button", name="Сохранить тариф").click()
        expect(row.locator("td").last).to_have_text("1.5")
        self.page.get_by_label("С даты").fill("2026-04-01")
        expect(self.page.get_by_text("В этом срезе ещё нет завершённых вызовов.")).to_be_visible()
        self.page.get_by_label("До даты, исключая").fill("2026-03-01")
        expect(self.page.get_by_text("Конец интервала должен быть позже начала.")).to_be_visible()
        self.assertEqual(self.errors, [])

    def test_launch_reject_edit_accept_report_through_ui(self):
        config = factory_preset("fast")
        for name, phase in config["phases"].items():
            phase["enabled"] = name in ("enrich", "plan")
        config["phases"]["enrich"]["settings"].update(respondent="human", code_research=False)
        config["phases"]["plan"]["gate"].update(mode="hybrid", max_retries=0)
        self.server.app.settings.save_workflow(self.task["id"], config)
        review_inputs = []

        def runner(**args):
            text = "Первый текст плана"
            if "Interview the task owner" in args["prompt"]:
                text = json.dumps(["Какой формат результата нужен?"])
            elif "Assess this phase output" in args["prompt"]:
                review_inputs.append(args["prompt"])
                text = json.dumps({"verdict": "reject" if len(review_inputs) == 1 else "pass",
                                   "feedback": "Укажите критерий"})
            return dict(text=text, status="ok", session_id="session", input_tokens=8,
                        output_tokens=3, cached_input_tokens=0)

        self.server.app.engine.runner = runner
        self.visit("graph")
        self.page.get_by_role("button", name="Запустить задачу").click()
        self.page.get_by_role("dialog").get_by_role("button", name="Запустить", exact=True).click()
        expect(self.page.get_by_text("Какой формат результата нужен?", exact=True).first).to_be_visible()
        answer = self.page.get_by_label("Ответ", exact=True)
        answer.press("Control+Enter")
        self.assertFalse(answer.evaluate("input => input.checkValidity()"))
        answer.fill("Отчёт Markdown")
        answer.press("Control+Enter")
        action = self.page.get_by_label("Действие", exact=True)
        action.select_option("edit_review")
        edit = self.page.get_by_label("Исправленный текст")
        expect(edit).to_have_value("Первый текст плана")
        edit.fill("План с критерием")
        confirm = self.page.get_by_role("button", name="Подтвердить решение")
        confirm.click()
        self.page.reload()
        action.select_option("accept")
        confirm.click()
        expect(self.page.locator(".mon-meta")).to_contain_text("Завершён", timeout=15000)
        self.page.get_by_role("button", name="Results", exact=True).click()
        self.page.get_by_role("button", name="Открыть отчёт").click()
        expect(self.page.locator(".mon-report")).to_contain_text(self.task["id"])
        self.assertIn("План с критерием", review_inputs[-1])
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()

