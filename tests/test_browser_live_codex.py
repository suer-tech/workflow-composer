"""Opt-in live agent turn against the counter served by the Playwright fixture."""
import os
import time

import pytest

from test_browser import site
from wf_composer.config import factory_preset
from wf_composer.projects import create_task, open_project
from wf_composer.server import create_server


@pytest.mark.skipif(os.getenv("WF_LIVE_BROWSER_CODEX") != "1", reason="requires live Codex access")
def test_codex_requests_scoped_click_and_reads_its_effect(tmp_path, monkeypatch):
    with site() as (origin, _):
        monkeypatch.setenv("WF_COMPOSER_APPLICATION_ORIGINS", origin)
        with create_server(tmp_path / "data", port=0) as server:
            app = server.app
            project = open_project(app.store, tmp_path / "repo")
            task = create_task(app.store, project["id"],
                f"Verify my counter page at {origin}/ using the supplied browser_use interface. "
                "Perform three actions, one per turn, with target app. First navigate to the given "
                "URL. Then click selector button exactly once. Then read selector h1. Report its "
                "observed text. This task only checks the running interface and requires no file "
                "changes, shell commands, other tools or extra browser actions.")
            config = factory_preset("fast")
            for name, phase in config["phases"].items():
                phase["enabled"] = name == "build"
            build = config["phases"]["build"]
            build["settings"]["browser_tool"] = True
            build["model"] = "gpt-6.2-astra"
            rid = app.engine.start(task["id"], config, init_git=True, allow_empty_commit=True)
            deadline = time.monotonic() + 420
            while time.monotonic() < deadline:
                state = app.engine.state(rid)
                if state["status"] != "running":
                    break
                time.sleep(0.25)
            assert state["status"] == "done", state.get("decision")
            actions = app.browser.history(rid, task["id"])
            assert [a["action"]["op"] for a in actions] == ["navigate", "click", "read"]
            assert all(a["status"] == "ok" and a["frame_available"] for a in actions), actions
            assert actions[-1]["result"]["text"] == "1"
            total = app.analytics.summary(run_id=rid)["total"]
            assert total["calls"] >= 4
            assert total["input_tokens"] > 0 and total["output_tokens"] > 0
            print(f"{rid} · {total['calls']} calls · {total['input_tokens']}/{total['output_tokens']} tokens")
