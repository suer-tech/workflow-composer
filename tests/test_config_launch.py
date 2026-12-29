import json
import re
from contextlib import closing
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode

from playwright.sync_api import expect, sync_playwright

from wf_composer.config import factory_preset
from wf_composer.projects import create_task, open_project
from wf_composer.server import create_server


def test_router_proposal_remains_editable_through_normal_launch(tmp_path, monkeypatch):
    monkeypatch.setattr("wf_composer.server.models", lambda: ["plan-writer", "plan-judge"])
    proposed = factory_preset("deep")
    for phase, record in proposed["phases"].items():
        record["enabled"] = phase in {"enrich", "plan", "verify", "review", "approve"}
    proposed["phases"]["enrich"]["settings"].update(depth="short", code_research=False)
    custom_judges = ("Lead QA", "Lead-QA", "__proto__")
    proposed["phases"]["plan"]["gate"]["reviewers"] = ["judge", *custom_judges]
    calls = []

    def runner(**request):
        calls.append(request)
        if "You select a workflow" in request["prompt"]:
            text = json.dumps({"config": proposed, "rationale": "Plan the UI change first."})
        elif "Interview the task owner" in request["prompt"]:
            text = '["What should the button say?"]'
        elif "Assess this phase output as " in request["prompt"]:
            text = '{"verdict":"pass","findings":false}'
        else:
            text = "# Implementation plan\n\n1. Update the button label."
        return {"text": text, "status": "ok", "input_tokens": 7, "output_tokens": 2,
                "cached_input_tokens": 0}

    server = create_server(tmp_path / "data", port=0, runner=runner)
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        project = open_project(server.app.store, tmp_path / "project")
        task = create_task(server.app.store, project["id"], "Edit a button")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.goto(server.origin + "/#" + urlencode(
                {"p": project["id"], "v": "graph", "t": task["id"]}))
            expect(page.get_by_role("heading", name="Карта фаз")).to_be_visible()
            page.keyboard.press("Control+k")
            page.get_by_role("button", name="Auto · подобрать граф").click()
            page.get_by_label("Затрагиваемые модули через запятую").fill("ui/button")
            page.get_by_role("button", name="Предложить граф").click()
            expect(page.get_by_text("Plan the UI change first.", exact=True)).to_be_visible()
            with closing(server.app.store.connect()) as db:
                assert db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
            page.get_by_role("button", name="Применить предложение").click()
            plan_lane = page.locator("[data-lane=plan][data-editing]")
            page.get_by_role("button", name="Открыть настройки Plan", exact=True).click()
            plan_lane.locator("[data-step=engine] summary").click()
            plan_lane.locator(".timeline-general .timeline-disclosure > summary").click()
            plan_lane.get_by_label("Движок SDD").select_option("openspec")
            plan_lane.get_by_label("Промпт исполнителя").fill("Use the saved plan instructions.")
            plan_lane.get_by_label("Модель исполнителя").select_option("plan-writer")
            for name in ("Судья", *custom_judges, "Решение человека"):
                plan_lane.get_by_label(name, exact=True).check()
            plan_lane.locator("[data-step=gate] summary").click()
            plan_lane.get_by_label("Модель · Судья", exact=True).select_option("plan-judge")
            plan_lane.get_by_label("Промпт ревьюера").fill("Check the button label.")
            for name in custom_judges:
                plan_lane.get_by_label("Промпт · " + name, exact=True).fill("Instructions for " + name)
            plan_lane.get_by_label("Модель · Lead QA", exact=True).select_option("plan-judge")
            for name in ("Security", "Correctness"):
                plan_lane.get_by_label(name, exact=True).check()
                plan_lane.get_by_label("Промпт · " + name, exact=True).fill("Instructions for " + name)
            plan_lane.get_by_label("Лимит повторов при отклонении").fill("4")
            page.locator(".phase-close").click()
            expect(page.locator(".graph-toolbar [role=status]")).to_have_text("Сохранено")
            page.reload()
            for phase in ("verify", "approve"):
                expect(page.locator(f'[data-phase={phase}]')).to_contain_text("Пропуск · Build выключен")
            expect(page.locator("[data-lane=review] [data-step=verdict]")).to_have_attribute("data-help", re.compile("Замечания → отчёт"))
            page.locator("[data-phase=review] .phase-title").click()
            page.get_by_role("switch", name="Фаза Review").click()
            page.locator(".phase-close").click()
            expect(page.locator("[data-lane=review]")).to_have_count(0)
            page.get_by_role("button", name="Открыть настройки Plan", exact=True).click()
            expect(plan_lane.get_by_label("Движок SDD")).to_have_value("openspec")
            expect(plan_lane.get_by_label("Модель исполнителя")).to_have_value("plan-writer")
            expect(plan_lane.get_by_label("Модель · Судья", exact=True)).to_have_value("plan-judge")
            for name in custom_judges:
                expect(plan_lane.get_by_label("Промпт · " + name, exact=True)).to_have_value(
                    "Instructions for " + name)
                assert server.app.settings.prompt_history(project["id"], "plan", "reviewer:" + name) == [
                    {"version": 1, "text": "Instructions for " + name}]
            expect(plan_lane.get_by_label("Лимит повторов при отклонении")).to_have_value("4")
            page.locator(".phase-close").click()
            page.get_by_role("button", name="Запустить задачу").click()
            with page.expect_response(lambda r: r.request.method == "POST"
                                      and r.url.endswith("/runs")) as launch:
                page.get_by_role("button", name="Запустить", exact=True).click()
            assert launch.value.ok, launch.value.text()
            rid = launch.value.json()["run_id"]
            page.get_by_label("Ответ", exact=True).fill("Save changes")
            server.app.settings.save_prompt(project["id"], "plan", "reviewer:security",
                                            "Instructions for future runs only")
            submit = page.get_by_role("button", name="Подтвердить решение")
            submit.click()
            expect(page.get_by_label("Действие", exact=True)).to_have_value("accept", timeout=15000)
            assert server.app.engine.state(rid)["decision"]["kind"] == "gate"
            assert len(calls) == 9
            submit.click()
            expect(page.locator(".mon-meta")).to_contain_text("Завершён", timeout=15000)
            page.get_by_role("button", name="Results", exact=True).click()
            page.get_by_role("button", name="Открыть отчёт").click()
            expect(page.locator(".mon-report")).to_contain_text("Save changes")
            browser.close()
        assert len(calls) == 9
        assert '"ui/button"' in calls[0]["prompt"]
        assert "Planning engine: openspec" in calls[2]["prompt"]
        assert "Use the saved plan instructions." in calls[2]["prompt"]
        assert calls[2]["model"] == "plan-writer"
        assert "Check the button label." in calls[3]["prompt"]
        assert calls[3]["model"] == "plan-judge"
        for name in custom_judges:
            request = next(call for call in calls if "Assess this phase output as " + name + "." in call["prompt"])
            assert request["prompt"].split("\n\n")[0] == "Instructions for " + name
            if name == "Lead QA":
                assert request["model"] == "plan-judge"
        for name in ("Security", "Correctness"):
            prompt = next(call["prompt"] for call in calls
                          if "Assess this phase output as " + name.lower() + "." in call["prompt"])
            assert prompt.split("\n\n")[0] == "Instructions for " + name
            assert "Instructions for future runs only" not in prompt
        assert (Path(project["path"]) / ".wf-composer" / "runs" / rid / "summary_report.md").is_file()
        assert server.app.analytics.summary(run_id=rid)["total"]["input_tokens"] == 56
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
