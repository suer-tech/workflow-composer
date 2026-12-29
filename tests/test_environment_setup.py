"""The active executor owns setup, independently of which phase runs first."""

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest
import test_artifact_revision as support

from wf_composer import (
    dependency_install,
    phase_quality,
    verify_routing,
)
from wf_composer import environment_setup as setup

case = support.case


def test_setup_before_build_and_diagnostics_without_hidden_agent(case, monkeypatch):
    case.enable("build", "verify")
    case.cfg["phases"]["verify"]["settings"].update(post_code=False, checks=["test"])
    (case.root / "repo" / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (case.root / "repo" / "test_a.py").write_text(
        "def test_a(): assert True\n", encoding="utf-8"
    )
    root = case.root / "repo"
    for cmd in (
        ["init", "-b", "main"],
        ["add", "."],
        [
            "-c",
            "user.name=Tests",
            "-c",
            "user.email=t@example.org",
            "commit",
            "-m",
            "base",
        ],
    ):
        subprocess.run(["git", "-C", str(root), *cmd], check=True, capture_output=True)
    executions = []
    run = phase_quality._run

    def execute(folder, argv, timeout=300):
        if "pytest" in argv and "-m" in argv:
            collect = "--collect-only" in argv
            executions.append(collect)
            return {
                "output": "collected 1" if collect else "fixture module unavailable",
                "exit_code": 0 if collect else 2,
                "error": "",
                "truncated": False,
            }
        return run(folder, argv, timeout)

    monkeypatch.setattr(phase_quality, "_run", execute)
    monkeypatch.setattr(phase_quality, "_python_tool", lambda *a: sys.executable)
    rid = case.start(init_git=True, allow_empty_commit=True)
    state = case.wait(rid, "done")
    assert support.calls(case, rid) == [
        "environment_setup",
        "build",
        "classification",
        "verify_analysis",
    ]
    assert executions == [True, False]
    assert "fixture module unavailable" in case.calls[-1]["prompt"]
    assert "environment.json" in case.calls[1]["prompt"]
    assert "environment.json" in case.calls[-1]["prompt"]
    assert "environment" not in verify_routing.destinations(["verify", "review"], [])
    assert "environment.json" in {r["name"] for r in state["artifacts"]}


def context(tmp_path, phase="test_first"):
    ctx = SimpleNamespace(
        workspace=tmp_path,
        phase=phase,
        task={"id": "task"},
        run_id="run",
        item={"id": "a"},
        state={"phases": ["test_first", "build", "verify"]},
        data={},
        config={
            "phases": {
                "verify": {"settings": {"checks": ["test"], "language": "python"}},
                phase: {"settings": {"checks": ["test"], "language": "python"}},
            }
        },
        commands=[],
        engine=SimpleNamespace(before_operation=lambda _: None, store=None),
    )
    ctx.files = {}
    ctx.check_workspace = lambda **kw: None
    ctx.artifact = lambda k, v: ctx.files.__setitem__(k, v) or k
    ctx.read = lambda name: ctx.files.get(name, "")
    ctx.checkpoint = lambda *a: None
    return ctx


def test_declared_dependency_reprobed_and_shared(tmp_path, monkeypatch):
    from wf_composer import git_ops

    ctx = context(tmp_path)
    (tmp_path / "test_a.py").write_text("def test_a(): pass")
    (tmp_path / "Dockerfile").write_text("RUN pip install other==5\n")
    installed = []
    observed = []
    stages = []

    def invoke(prompt, stage):
        stages.append(stage)
        if not installed:
            assert "missing other" in prompt
            return json.dumps(
                {
                    "action": "install",
                    "reason": "dependency",
                    "packages": [
                        {
                            "package": "other",
                            "project": ".",
                            "source": "Dockerfile",
                            "reason": "Import required",
                        }
                    ],
                }
            )
        assert "collected 10" in prompt
        return '{"action":"ready","reason":"collected"}'

    ctx.call = invoke

    def install(ctx, item, choice, proposal, run):
        assert set(proposal) == {"package", "source", "reason"}
        installed.append(proposal["package"])
        return {
            "status": "installed",
            "output": "pip check OK",
            "package": proposal["package"],
        }

    def execute(folder, argv, timeout=300):
        assert "--collect-only" in argv
        observed.append(argv)
        return {
            "output": "collected 10" if installed else "missing other",
            "exit_code": 0 if installed else 2,
            "error": "",
            "truncated": False,
        }

    monkeypatch.setattr(
        git_ops, "check_run_workspace", lambda *a, **kw: {"tree": "same"}
    )
    monkeypatch.setattr(phase_quality, "_run", execute)
    monkeypatch.setattr(phase_quality, "_python_tool", lambda *a: sys.executable)
    monkeypatch.setattr(setup, "ensure_choice", lambda *a: {})
    monkeypatch.setattr(dependency_install, "install_dependency", install)
    setup.prepare(ctx)
    assert installed == ["other"] and stages == ["environment_setup"] * 2
    assert len(observed) == 2
    assert (
        json.loads(ctx.files["environment.json"])["operations"][0]["result"]["package"]
        == "other"
    )
    ctx.phase = "build"
    ctx.data = {}
    setup.prepare(ctx)
    assert len(observed) == 2


def test_custom_command_not_imported(tmp_path, monkeypatch):
    ctx = context(tmp_path)
    monkeypatch.setattr(
        phase_quality,
        "_check_command",
        lambda *a: pytest.fail("imported an arbitrary module"),
    )
    item = {
        "argv": ["python", "-m", "custom"],
        "cwd": ".",
        "purpose": "test",
        "language": "python",
        "detected": "Выбрана команда",
    }
    assert setup._probe(ctx, item, 0, 0)["method"] == "inventory"


def test_collection_changes_cannot_be_ignored(tmp_path, monkeypatch):
    from wf_composer import git_ops

    ctx = context(tmp_path)
    trees = iter([{"tree": "a"}, {"tree": "b"}])
    monkeypatch.setattr(git_ops, "check_run_workspace", lambda *a, **kw: next(trees))
    with pytest.raises(git_ops.WorkspaceChanged), setup._unchanged(ctx, {}):
        pass


def test_verify_explicit_reference_updates_existing_finding():
    from wf_composer.findings import quality_failure

    ctx = SimpleNamespace(
        state={},
        phase="verify",
        sid="S1",
        item={"id": "v1"},
        checkpoint=lambda *a: None,
    )
    quality_failure(ctx, {"decision": {"route": "verify", "reason": "Need proof"}})
    first = ctx.state["findings"][0]
    ctx.item = {"id": "v2"}
    quality_failure(
        ctx,
        {
            "decision": {
                "route": "human",
                "reason": "Missing again",
                "finding_id": first["id"],
            }
        },
    )
    assert len(ctx.state["findings"]) == 1 and first["target"] == "human"
    assert first["history"][-1]["attempt"] == "v2"
    ctx.sid = "S2"
    quality_failure(
        ctx,
        {
            "decision": {
                "route": "human",
                "reason": "Other Story",
                "finding_id": first["id"],
            }
        },
    )
    assert (
        len(ctx.state["findings"]) == 2 and ctx.state["findings"][1]["story_id"] == "S2"
    )
