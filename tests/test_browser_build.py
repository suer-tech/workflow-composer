"""Exercise a Build tool turn, the live monitor, and restoration across processes."""
import json
import multiprocessing
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode

import pytest
from playwright.sync_api import Locator, expect, sync_playwright

from test_acceptance_flow import Client, seed_project, wait_for
from test_browser import site


def test_build_browser_feed_past_one_page_and_restart(tmp_path, monkeypatch):
    # The button sends a request so a second click stays observable across browser restarts.
    page_body = b"""<button onclick="fetch('/count');document.querySelector('h1').innerText++">Add</button><h1>0</h1>"""
    with site(body=page_body) as (app, hits), sync_playwright() as driver:
        monkeypatch.setenv("WF_COMPOSER_APPLICATION_ORIGINS", app)
        turns = []
        def runner(**kwargs):
            prompt = kwargs["prompt"]
            if "Implement this story in the worktree" in prompt:
                response = {"browser_use": {"target": "app", "op": "navigate", "url": app}}
            elif prompt.startswith("Browser action result:"):
                row = json.loads(prompt.split("\n", 1)[0].split(": ", 1)[1])
                assert row["status"] == "ok", row
                turns.append(row["action"]["op"])
                if turns == ["navigate"]:
                    response = {"browser_use": {"target": "app", "op": "click", "selector": "button"}}
                else:
                    response = {"status": "already_satisfied", "evidence": "Application click completed."}
            else:
                response = "Plan for checking the interface."
            return {"status": "ok", "text": response if isinstance(response, str) else json.dumps(response),
                    "session_id": "test-session", "input_tokens": 1, "output_tokens": 1}

        root, data = tmp_path / "repo", tmp_path / "state"
        seed_project(root)
        client = Client(data, runner)
        chrome = driver.chromium.launch()
        try:
            project = client.request("projects", {"path": str(root), "key": "BRW"})
            pid = project["id"]
            task = client.request(f"projects/{pid}/tasks", {"prompt": "Check the local counter."})
            tid = task["id"]
            cfg = client.request("presets")["fast"]
            for name, phase in cfg["phases"].items():
                phase["enabled"] = name in {"build", "approve"}
            cfg["phases"]["build"]["settings"]["browser_tool"] = True
            cfg["phases"]["approve"]["settings"]["condition"] = "always"
            cfg["completion"]["auto_commit"] = False
            client.request(f"tasks/{tid}/config", {"config": cfg})
            rid = client.request(f"tasks/{tid}/runs", {})["run_id"]
            waiting = wait_for(client, "runs/" + rid, {"waiting"})
            decision = waiting["decision"]
            assert decision["kind"] == "approve"
            assert turns == ["navigate", "click"]
            service = client.server.app.browser
            completed = service.history(rid, tid)
            clicked = completed[-1]
            assert service.frame(rid, tid, clicked["cursor"]).startswith(b"\x89PNG")
            assert service.browser_use(rid, tid, clicked["action_id"], clicked["action"]) == clicked
            probe = service.browser_use(rid, tid, "after-completion",
                {"op": "read", "target": "app", "selector": "h1"})
            assert probe["status"] == "error" and "Navigate" in probe["error"]
            client.request(f"runs/{rid}/decisions", {"decision_id": decision["decision_id"],
                "revision": decision["revision"], "action": "accept", "args": {}})
            wait_for(client, "runs/" + rid, {"done"})
            # A different story with an unresolved action must not hide the rest of the feed.
            with client.server.app.store.transaction() as con:
                con.execute("""INSERT INTO browser_actions(run_id,story_id,action_id,action_json,status)
                    VALUES (?, 'other', 'uncertain', '{"op":"click"}', 'running')""", (rid,))
            assert service.browser_use(rid, tid, "reopen", {"op":"navigate", "target":"app", "url":app})["status"] == "ok"
            for index in range(100):
                row = service.browser_use(rid, tid, str(index), {"op": "read", "target": "app",
                    "selector": "h1", "screenshot": False})
                assert row["status"] == "ok", row

            page = chrome.new_page()
            fragment = "/#" + urlencode({"p": pid, "v": "monitor", "t": tid, "section": "log", "panel": "browser"})
            page.goto(client.server.origin + fragment)
            feed = page.locator(".mon-feed")
            expect(feed.locator("li")).to_have_count(105, timeout=16000)
            expect(feed).to_contain_text("Действие выполняется")
            page.get_by_label("Story", exact=True).select_option(tid)
            expect(feed.locator("li")).to_have_count(104)
            for _ in range(2):
                page.reload()
                expect(feed.locator("li")).to_have_count(104, timeout=16000)
                expect(feed.locator("strong", has_text="click")).to_have_count(1)
            assert hits.count("/count") == 1
            for suffix in ("", "&story_id=other"):
                with pytest.raises(AssertionError, match="400"):
                    client.request(f"runs/{rid}/browser?after={2**64}{suffix}")
            client.close()
            client = None
            client = Client(data, runner)
            restored = client.request(f"runs/{rid}/browser?story_id=other")
            assert [r["status"] for r in restored] == ["interrupted"]
            page.goto(client.server.origin + fragment)
            expect(feed.locator("li")).to_have_count(105, timeout=16000)
            expect(feed).to_contain_text("interrupted")
            assert hits.count("/count") == 1
        finally:
            chrome.close()
            if client is not None:
                client.close()

def _crash_after_click(root, data, origin):
    """Stop the disposable server process after the application acknowledges the click."""
    click = Locator.click

    def click_and_exit(button, *args, **kwargs):
        click(button, *args, **kwargs)
        button.page.get_by_text("counted", exact=True).wait_for(timeout=10000)
        os._exit(47)

    Locator.click = click_and_exit

    def runner(**kwargs):
        if kwargs["prompt"].startswith("Browser action result:"):
            action = {"target": "app", "op": "click", "selector": "button"}
        else:
            action = {"target": "app", "op": "navigate", "url": origin}
        return {"status": "ok", "text": json.dumps({"browser_use": action}), "session_id": "crash-test"}

    client = Client(data, runner)
    try:
        project = client.request("projects", {"path": str(root), "key": "BRW"})
        task = client.request(f"projects/{project['id']}/tasks", {"prompt": "Check the local counter."})
        cfg = client.request("presets")["fast"]
        for name, phase in cfg["phases"].items():
            phase["enabled"] = name == "build"
        cfg["phases"]["build"]["settings"]["browser_tool"] = True
        cfg["completion"]["auto_commit"] = False
        client.request(f"tasks/{task['id']}/config", {"config": cfg})
        rid = client.request(f"tasks/{task['id']}/runs", {})["run_id"]
        wait_for(client, "runs/" + rid, {"done", "waiting", "failed"})
        raise AssertionError("Expected the server to exit during the browser click")
    finally:
        client.close()


def test_interrupted_build_click_resumes_with_observation(tmp_path, monkeypatch):
    root, data = tmp_path / "repo", tmp_path / "data"
    seed_project(root)
    body = b"""<button onclick="fetch('/count').then(() => document.querySelector('h1').innerText='counted')">Add</button><h1>0</h1>"""
    with site(body=body) as (origin, hits):
        monkeypatch.setenv("WF_COMPOSER_APPLICATION_ORIGINS", origin)
        child = multiprocessing.get_context("spawn").Process(target=_crash_after_click, args=(root, data, origin))
        child.start()
        try:
            child.join(60)
            assert child.exitcode == 47
        finally:
            if child.is_alive():
                child.terminate()
                child.join(10)
            child.close()
        with closing(sqlite3.connect(data / "composer.sqlite3")) as db:
            rid, tid = db.execute("SELECT run_id, task_id FROM runs").fetchone()
        assert hits.count("/count") == 1

        observations = []
        def resume(**kwargs):
            result = json.loads(kwargs["prompt"].split("\n", 1)[0].removeprefix("Browser action result: "))
            observations.append(result["observation"])
            evidence = {"status": "already_satisfied", "evidence": result["observation"]}
            return {"status": "ok", "text": json.dumps(evidence), "session_id": kwargs["session_id"]}

        client = Client(data, resume)
        run = "runs/" + rid
        try:
            for kind, action, args in [("interrupted", "retry", {}),
                                       ("browser_interrupted", "answer", {"answer": "Observed exactly one click."})]:
                state = wait_for(client, run, {"waiting"})
                decision = state["decision"]
                assert decision["kind"] == kind
                if kind == "browser_interrupted":
                    entry = decision["details"]["action"]
                    assert entry["action"]["op"] == "click" and entry["missing_frame"]
                client.request(run + "/decisions", {"decision_id": decision["decision_id"],
                    "revision": decision["revision"], "action": action, "args": args})
            finished = wait_for(client, run, {"done"})
            report = next(item for item in finished["artifacts"] if item["name"] == "summary_report.md")
            assert (Path(finished["workspace"]) / report["path"]).read_text(encoding="utf-8").strip()
            assert observations == ["Observed exactly one click."]
            rows = client.request(run + "/browser?story_id=" + tid)
            assert [(r["action"]["op"], r["status"]) for r in rows] == [("navigate", "ok"), ("click", "interrupted")]
            assert rows[-1]["action_id"] == entry["action_id"]
            assert hits.count("/count") == 1
        finally:
            client.close()
