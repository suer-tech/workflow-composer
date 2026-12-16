"""Create a new, independent comparison repository and ordinary eight-phase task."""
import argparse
from pathlib import Path
import shutil
import subprocess
from urllib.parse import urlencode

from wf_composer import projects
from wf_composer.config import factory_preset, normalise_config
from wf_composer.settings import SettingsService
from wf_composer.store import Store


def workflow():
    config = factory_preset("fast")
    config["preset_name"] = "custom"
    phases = config["phases"]
    for phase in phases.values():
        phase["enabled"] = True
    for name in ("enrich", "plan", "test_first", "build"):
        phases[name]["gate"].update(mode="agent", reviewers=["judge"], max_retries=1)
    phases["enrich"]["settings"].update(briefing=False, code_research=True, scope_decider="agent")
    phases["plan"]["settings"]["decomposition_mode"] = "auto"
    phases["test_first"]["settings"]["cfg"] = True
    phases["verify"]["settings"].update(checks=["test"], language="python")
    phases["review"]["settings"].update(roles=["correctness"], clean_runs_required=1)
    phases["approve"]["settings"]["condition"] = "always"
    return normalise_config(config)


def prepare(root, store):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=False)
    example = Path(__file__).with_name("comparison")
    for name in ("threshold.py", ".gitignore", "TASK.md"):
        shutil.copyfile(example / name, root / name)
    for args in (["init", "-q"], ["add", "--", "threshold.py", ".gitignore", "TASK.md"],
                 ["-c", "user.name=Workflow Composer", "-c", "user.email=example@localhost",
                  "commit", "-qm", "Initial comparison example"]):
        subprocess.run(["git", *args], cwd=root, check=True)
    project = projects.open_project(store, root, name="Сравнение с порогом")
    task = projects.create_task(store, project["id"], (root / "TASK.md").read_text("utf-8").strip(),
                                slug="strict-less")
    settings = SettingsService(store)
    settings.save_workflow(task["id"], workflow())
    settings.save_template(project["id"], "Сравнение · восемь фаз", workflow())
    return project, task


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    project, task = prepare(args.project, Store(args.data_dir / "composer.sqlite3"))
    print(f"http://127.0.0.1:{args.port}/#" + urlencode(dict(p=project["id"], v="graph", t=task["id"])))
