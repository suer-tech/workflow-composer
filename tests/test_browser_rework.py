import json

from test_acceptance_flow import Client, seed_project, wait_for
from test_browser import site


def test_rework_starts_with_fresh_browser_storage_and_keeps_history(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    seed_project(root)
    body = b"""<script>
        document.title = localStorage.getItem('visited') || 'fresh';
        localStorage.setItem('visited', 'returning');
    </script>"""
    titles = []
    with site(body=body) as (origin, _):
        monkeypatch.setenv("WF_COMPOSER_APPLICATION_ORIGINS", origin)

        def runner(**kwargs):
            prompt = kwargs["prompt"]
            if prompt.startswith("Browser action result: "):
                result = json.loads(prompt.split("\n", 1)[0].removeprefix("Browser action result: "))
                titles.append(result["result"]["title"])
                response = json.dumps({"status": "already_satisfied", "evidence": "Page title: " + titles[-1]})
            else:
                response = json.dumps({"browser_use": {"target": "app", "op": "navigate", "url": origin}})
            return {"status": "ok", "text": response, "session_id": "build-session"}

        client = Client(tmp_path / "state", runner)
        try:
            project = client.request("projects", {"path": str(root), "key": "BRW"})
            task = client.request(f"projects/{project['id']}/tasks", {"prompt": "Verify this local page."})
            task_route = f"tasks/{task['id']}"
            cfg = client.request("presets")["fast"]
            for name, phase in cfg["phases"].items():
                phase["enabled"] = name in {"build", "approve"}
                phase["gate"]["mode"] = "off"
            cfg["phases"]["build"]["settings"]["browser_tool"] = True
            cfg["phases"]["approve"]["settings"]["condition"] = "always"
            cfg["completion"]["auto_commit"] = False
            client.request(task_route + "/config", {"config": cfg})
            run = "runs/" + client.request(task_route + "/runs", {})["run_id"]
            for action in ("rework", "accept"):
                decision = wait_for(client, run, {"waiting"})["decision"]
                assert decision["kind"] == "approve", decision
                client.request(run + "/decisions", {"decision_id": decision["decision_id"],
                    "revision": decision["revision"], "action": action, "args": {}})
            wait_for(client, run, {"done"})
            assert titles == ["fresh", "fresh"]
            rows = client.request(run + "/browser?story_id=" + task["id"])
            assert [r["result"]["title"] for r in rows] == titles
            assert rows[0]["action_id"] != rows[1]["action_id"]
            assert all(r["frame_available"] for r in rows)
        finally:
            client.close()
