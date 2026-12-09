"""Verify Git history at both approval pauses and after final HTTP delivery."""
from pathlib import Path
import tempfile
import unittest

from test_acceptance_flow import Client, ScriptedCodex, git, seed_project, wait_for


class DeliveryRunner(ScriptedCodex):
    def __call__(self, *, prompt, **options):
        response = super().__call__(prompt=prompt, **options)
        if "Write one Conventional Commits subject" in prompt:
            response["text"] = "feat: deliver accepted file"
        return response


class DeliveryHTTPTest(unittest.TestCase):
    def test_rework_then_accept_delivers_one_commit_and_reports_sha(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = root / "repo"
            base = seed_project(repository)
            client = Client(root / "state", DeliveryRunner())
            try:
                project = client.request("projects", {"path": str(repository)})
                task = client.request(f"projects/{project['id']}/tasks", {"prompt": "FIRST_ASSIGNMENT"})
                config = client.request("presets")["fast"]
                for phase, settings in config["phases"].items():
                    settings["enabled"] = phase in {"build", "approve"}
                config["phases"]["approve"]["settings"]["condition"] = "always"
                config["completion"]["auto_commit"] = True
                run = client.request(f"tasks/{task['id']}/runs", {"config": config, "merge": True})
                route = "runs/" + run["run_id"]
                for action in ("rework", "accept"):
                    state = wait_for(client, route, {"waiting"})
                    decision = state["decision"]
                    self.assertEqual(decision["kind"], "approve", decision)
                    workspace = Path(state["workspace"])
                    self.assertEqual(git(workspace, "rev-parse", "HEAD"), base)
                    self.assertEqual(git(repository, "rev-parse", "HEAD"), base)
                    client.request(route + "/decisions", {
                        "decision_id": decision["decision_id"], "revision": decision["revision"],
                        "action": action, "args": {},
                    })
                done = wait_for(client, route, {"done"})
                delivery = done["delivery"]
                self.assertTrue(delivery["merged"])
                sha = delivery["commit"]
                self.assertEqual(git(repository, "rev-parse", "HEAD"), sha)
                self.assertEqual(git(workspace, "rev-parse", "HEAD^"), base)
                self.assertEqual(git(repository, "show", "HEAD:first.txt"), "complete")
                self.assertEqual(git(repository, "log", "-1", "--format=%s"), delivery["message"])
                self.assertIn(sha, client.request(route + "/report")["content"])
            finally:
                client.close()
