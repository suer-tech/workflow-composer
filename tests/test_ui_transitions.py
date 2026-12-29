"""Exercise the map with real Verify failures, transitions, and an approval pause."""
import json
import re
import sys
from threading import Event
from urllib.parse import quote, urlencode

import pytest
from playwright.sync_api import expect, sync_playwright

import test_acceptance_flow as flow
from test_ui_graph import assert_map_geometry


class CorrectionRunner(flow.ScriptedCodex):
    def __init__(self, return_phase):
        super().__init__()
        self.return_phase = return_phase
        self.release_build = Event()
        self.rejected = False
        self.advisory_models = []

    def __call__(self, *, prompt, **kwargs):
        result = super().__call__(prompt=prompt, **kwargs)
        if "Inspect the frozen diff, source and test design." in prompt:
            result["text"] = json.dumps({"reason":"Single fixed verification command",
                                         "checks":[{"id":"test:1","mode":"full"}]})
        if "Verify · анализ результатов." in prompt:
            failed = self.builds[-1] == "second" and self.builds.count("second") == 1
            result["text"] = json.dumps({"route": "build" if failed else "review",
                                         "reason": "Файл second.txt неполный" if failed else "Обе проверки пройдены"})
        if "Review · анализ заключений." in prompt:
            fixed = self.builds[-1] == "first" or self.builds.count("second") >= 3
            result["text"] = json.dumps({
                "route": "approve" if fixed else "build",
                "reason": ("Замечание устранено, обе проверки прошли" if fixed
                           else "После исправления файла осталось независимое замечание ревьюера"),
            })
        if "Проверяемая попытка · " in prompt and (
            "Verify · анализ результатов." in prompt or "Review · анализ заключений." in prompt
        ):
            rows = json.loads(prompt.rsplit("Отклонённые попытки · ", 1)[1].splitlines()[0])
            result["text"] = json.dumps(dict(json.loads(result["text"]), reviewed_attempts=[r["id"] for r in rows]))
        if "Assess this phase output as judge." in prompt:
            self.advisory_models.append(kwargs["model"])
            result["text"] = json.dumps({
                "verdict": "pass" if self.return_phase == "Verify" else "reject",
                "feedback": "Общий результат проверен",
            })
        if ("Implement this story in the worktree" in prompt
                and self.builds[-1] == "second"
                and self.builds.count("second") == (3 if self.return_phase == "Review" else 2)):
            assert self.release_build.wait(45)
        if "Review the current story changes as" in prompt:
            reject = self.builds[-1] == "second" and not self.rejected
            result["text"] = json.dumps({"verdict": "reject" if reject else "pass",
                                         "feedback": "Исправить результат" if reject else ""})
            self.rejected |= reject
        return result


@pytest.mark.parametrize("return_phase", ["Verify", "Review"])
def test_quality_return_and_approval_pause(tmp_path, return_phase):
    repo = tmp_path / "repo"
    flow.seed_project(repo)
    runner = CorrectionRunner(return_phase)
    client = flow.Client(tmp_path / "state", runner)
    try:
        project = client.request("projects", {"path": str(repo), "key": "MAP"})
        pid = project["id"]
        client.request(f"projects/{pid}/commands", {
            "language": "python", "purpose": "test", "argv": [sys.executable, "verify.py"],
        })
        task = client.request(f"projects/{pid}/tasks", {"prompt": "Проверить поставку двух файлов"})
        route = "tasks/" + quote(task["id"], safe="")
        client.request(route + "/hierarchy", {"action": "accept",
                       "revision": client.request(route + "/hierarchy")["revision"], "epics": flow.AcceptanceFlow.hierarchy()})
        config = flow.AcceptanceFlow().configure(client.request("presets")["fast"])
        config["phases"]["approve"]["gate"].update(
            mode="agent" if return_phase == "Verify" else "hybrid",
            reviewers=["judge"], reviewer_models={"judge": "acceptance-judge"})
        if return_phase == "Review":
            review = config["phases"]["review"]
            review["enabled"] = True
            review["settings"].update(roles=["correctness"], trigger="immediate", adversarial=False)
            review["gate"]["mode"] = "off"
        client.request(route + "/config", {"config": config})
        prompts = f"projects/{pid}/prompts"
        first_instruction = {"phase": "plan", "role": "executor", "text": "Первая версия плана"}
        client.request(prompts, first_instruction)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                page.goto(client.server.origin + "/#" + urlencode({"p": pid, "v": "graph", "t": task["id"]}))
                page.get_by_role("button", name="Запустить задачу").click()
                page.get_by_role("dialog").get_by_role("button", name="Запустить", exact=True).click()
                trace = page.locator(".graph-actual-return")
                expect(page.locator(".command-telemetry")).to_be_hidden()
                expect(page.locator(".graph-map .marker-legend, .graph-map .review-guidance, .command-sections")).to_have_count(0)
                # This includes the first Story and up to two complete return cycles.
                expect(trace).to_have_attribute("title", f"{return_phase} → Build · S2", timeout=120000)
                edge = page.locator(f'.return-link[data-from="{return_phase.lower()}"][data-to="build"]')
                expect(edge).to_have_attribute("data-state", "active")
                expect(edge).to_have_attribute("data-count", "1")
                expect(page.locator(".graph-node[data-phase=build]")).to_have_attribute("data-state", "running")
                if return_phase == "Review":
                    left = config["phases"]["build"]["settings"]["max_corrections"] - 2
                    note = page.locator(".graph-map [data-phase=review] .phase-title")
                    expect(note).to_have_attribute("title", re.compile("S2 · При замечаниях исполнитель Review"))
                    expect(note).to_have_attribute("title", re.compile(f"Осталось исправлений · {left}"))
                runner.release_build.set()
                waiting = page.locator('.graph-node[data-phase="approve"]')
                expect(waiting).to_have_attribute("data-state", "waiting", timeout=45000)
                expect(edge).to_have_attribute("data-state", "past")
                expect(trace).to_have_attribute("title", f"{return_phase} → Build · S2")
                expect(page.locator(f".graph-node[data-phase={return_phase.lower()}] .graph-actual-return")).to_be_visible()
                expect(waiting).to_contain_text("Ожидает решения")
                assert_map_geometry(page)
                expect(page.locator(".command-telemetry .metric span")).to_have_text([
                    "ТОКЕНЫ · ВХОД / ВЫХОД", "АКТИВНЫЕ WORKTREE", "ВРЕМЯ"])
                prior_engine = config["phases"]["plan"]["settings"]["engine"]
                config["phases"]["plan"]["settings"].update(engine="openspec", decomposition_mode="manual")
                client.request(route + "/config", {"config": config})
                client.request(prompts, {**first_instruction, "text": "Вторая версия плана"})
                page.reload()
                verdict = "Pass" if return_phase == "Verify" else "Reject"
                recommendation = f"judge · acceptance-judge · {verdict} · Общий результат проверен"
                expect(page.get_by_text(recommendation, exact=True)).to_have_count(1)
                assert runner.advisory_models == ["acceptance-judge"]
                expect(trace).to_have_attribute("title", f"{return_phase} → Build · S2")
                page.get_by_role("button", name="Свернуть шаги").click()
                page.get_by_role("button", name="Развернуть шаги").click()
                assert_map_geometry(page)
                page.locator(".graph-node[data-phase=plan]").locator(".phase-title").click()
                historical_plan = page.locator("[data-lane=plan][data-editing]")
                expect(historical_plan.get_by_label("Движок SDD")).to_have_value(prior_engine)
                expect(historical_plan.get_by_label("Декомпозиция")).to_have_value("existing")
                expect(historical_plan.get_by_label("Движок SDD")).to_be_disabled()
                historical = page.get_by_label("Промпт исполнителя")
                expect(historical).to_be_disabled()
                expect(historical).to_have_value(first_instruction["text"])
                page.locator(".phase-close").click()
                page.get_by_role("button", name="Сведения о запуске").click()
                expect(page.get_by_role("button", name="Commit · автокоммит")).to_be_disabled()
                page.keyboard.press("Escape")
                expect(trace).to_have_attribute("title", f"{return_phase} → Build · S2")
                if return_phase == "Verify":
                    page.get_by_label("Действие", exact=True).select_option("rework")
                    page.get_by_label("Фаза доработки").select_option("build")
                    page.get_by_label("S1", exact=True).uncheck()
                    page.get_by_role("button", name="Подтвердить решение").click()
                    expect(trace).to_have_attribute("title", "Approve → Build · S2", timeout=20000)
                    expect(waiting).to_have_attribute("data-state", "waiting", timeout=60000)
                    expect(page.locator('.return-link[data-from="approve"][data-to="build"]')).to_have_attribute("data-count","1")
                    expect(edge).to_have_attribute("data-count","1")
                page.get_by_label("Действие", exact=True).select_option("accept")
                page.get_by_role("button", name="Подтвердить решение").click()
                expect(waiting).to_have_attribute("data-state", "past", timeout=15000)
                expect(waiting.locator(".phase-check")).to_have_accessible_name("Фаза пройдена")
                assert runner.builds == ["first", "second", "second", "second"]
                assert runner.advisory_models == ["acceptance-judge"] * (2 if return_phase == "Verify" else 1)
                page.get_by_role("button", name="Настройки", exact=True).click()
                page.get_by_role("button", name="Аналитика", exact=True).click()
                expect(page.locator('[data-chart=returns] strong')).to_have_text("2")
                expect(page.locator('[data-chart=returns] li b')).to_have_text(
                    ["1", "1", "0"] if return_phase == "Review" else ["1", "0", "1"])
            finally:
                browser.close()
    finally:
        runner.release_build.set()
        client.close()
