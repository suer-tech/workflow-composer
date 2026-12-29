"""Loopback HTTP, real call persistence, and historical tariff entry through Chromium."""
from contextlib import closing
from threading import Thread
from urllib.parse import urlencode

from playwright.sync_api import expect, sync_playwright

from wf_composer.engine_context import RunContext
from wf_composer.engine_storage import dump, now
from wf_composer.projects import create_task, open_project
from wf_composer.server import create_server


def test_reviewer_usage_and_tariff_in_dashboard(tmp_path):
    replies = iter([
        dict(model="metered", input_tokens=1000, cached_input_tokens=200, output_tokens=500),
        dict(input_tokens=12, output_tokens=8),
    ])

    def runner(**request):
        assert request["model"] is None
        return dict(text="ok", status="ok", **next(replies))

    server = create_server(tmp_path / "state", port=0, runner=runner)
    worker = Thread(target=server.serve_forever)
    worker.start()
    try:
        store = server.app.store
        project = open_project(store, tmp_path / "repo")
        assert project["timezone"] == ""
        task = create_task(store, project["id"], "Review the UI")
        state = dict(task=task, queue=[dict(id="attempt", phase="review", story_id="S1")],
                     sessions={}, stories=[], project_root=project["path"], commands=[], status="running")
        with store.transaction() as db:
            db.execute("""INSERT INTO runs (run_id,task_id,project_id,workspace,status,revision,
                    config_json,state_json,created_at,updated_at) VALUES ('r',?,?,?,'running',0,'{}',?,?,?)""",
                       (task["id"], project["id"], project["path"], dump(state), now(), now()))
            row = db.execute("SELECT * FROM runs WHERE run_id='r'").fetchone()
        ctx = RunContext(server.app.engine, row, state)
        for agent in ("Security", "Correctness"):
            ctx.dispatch("Review interface quality", "reviewer", None, False, agent)
        with closing(store.connect()) as db:
            assert [tuple(r) for r in db.execute("SELECT agent,model FROM calls ORDER BY rowid")] == [
                ("Security", "metered"), ("Correctness", None)]
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.goto(server.origin + "/#" + urlencode(dict(p=project["id"], v="analytics")))
            page.get_by_label("Группировка").select_option("agent")
            expect(page.get_by_role("row", name="Security", exact=False)).to_contain_text("неполная стоимость")
            expect(page.locator('[data-chart=tokens] li').filter(has_text="Security")).to_contain_text("1 500")
            expect(page.locator('[data-chart=cost] strong')).to_have_text("—")
            page.get_by_text("Тарифы моделей", exact=True).click()
            for label, value in [("Название модели","metered"), ("Действует с (UTC)","2020-01-01"),
                                 ("Ввод, USD за 1000","1"), ("Вывод, USD за 1000","2"),
                                 ("Кешированный ввод, USD за 1000 (необязательно)",".25")]:
                page.get_by_label(label, exact=True).fill(value)
            page.get_by_role("button", name="Сохранить тариф").click()
            expect(page.get_by_text("Тариф сохранён.")).to_be_visible()
            expect(page.get_by_role("row", name="Security", exact=False)).to_contain_text("1.85")
            expect(page.locator("tfoot")).to_contain_text("1.85")
            expect(page.locator('[data-chart=cost] strong')).to_have_text("$1.85")
            expect(page.locator('[data-chart=returns] strong')).to_have_text("0")
            expect(page.locator("tfoot")).to_contain_text("неполная стоимость")
            page.get_by_label("Группировка").select_option("model")
            unknown = page.get_by_role("row", name="Модель неизвестна", exact=False)
            expect(unknown).to_contain_text("12")
            expect(unknown).to_contain_text("неполная стоимость")
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.reload()
            page.get_by_text("Тарифы моделей", exact=True).click()
            expect(page.locator("details li").filter(has_text="metered")).to_contain_text("0.25")
            browser.close()
        total = server.app.analytics.summary(run_id="r")["total"]
        assert (total["input_tokens"], total["output_tokens"]) == (1012, 508)
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


def test_enrich_plan_report_matches_dashboard(tmp_path):
    from pathlib import Path
    from wf_composer.config import factory_preset

    def runner(**request):
        interview = "Interview the task owner" in request["prompt"]
        return dict(text='["Which label?"]' if interview else "# Update the label", model="ledger",
                    status="ok", input_tokens=7 if interview else 11,
                    output_tokens=2 if interview else 4, cached_input_tokens=0)

    server = create_server(tmp_path / "state", port=0, runner=runner)
    worker = Thread(target=server.serve_forever)
    worker.start()
    try:
        project = open_project(server.app.store, tmp_path / "repo")
        task = create_task(server.app.store, project["id"], "Edit a label")
        cfg = factory_preset("fast")
        for phase, settings in cfg["phases"].items():
            settings["enabled"] = phase in ("enrich", "plan")
        server.app.settings.save_workflow(task["id"], cfg)
        server.app.analytics.add_tariff("ledger", "2020-01-01", 1, 2)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.goto(server.origin + "/#" + urlencode(dict(p=project["id"], v="graph", t=task["id"])))
            page.get_by_role("button", name="Запустить задачу").click()
            with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/runs")) as launch:
                page.get_by_role("button", name="Запустить", exact=True).click()
            rid = launch.value.json()["run_id"]
            page.get_by_label("Ответ", exact=True).fill("Save")
            page.get_by_role("button", name="Подтвердить решение").click()
            expect(page.locator(".mon-meta")).to_contain_text("Завершён")
            page.get_by_role("button", name="Results", exact=True).click()
            page.get_by_role("button", name="Открыть отчёт").click()
            expect(page.locator(".mon-report")).to_contain_text("0.030")
            page.get_by_role("button", name="Настройки", exact=True).click()
            page.get_by_role("button", name="Аналитика", exact=True).click()
            for scope in ("", task["id"]):
                page.get_by_label("Область", exact=True).select_option(scope)
                expect(page.locator("tbody tr")).to_have_count(2)
                expect(page.locator("tfoot tr").locator("th, td")).to_have_text(["Итого","2","18","6","0.030"])
            browser.close()
        report = Path(project["path"]) / ".wf-composer" / "runs" / rid / "summary_report.md"
        assert "| Итого | 2 | 18 | 6 | 0.030 |" in report.read_text(encoding="utf-8")
        with closing(server.app.store.connect()) as db:
            assert [tuple(r) for r in db.execute(
                "SELECT phase,input_tokens,output_tokens FROM calls WHERE run_id=? ORDER BY rowid", (rid,)
            )] == [("enrich", 7, 2), ("plan", 11, 4)]
    finally:
        server.shutdown()
        worker.join()
        server.server_close()
