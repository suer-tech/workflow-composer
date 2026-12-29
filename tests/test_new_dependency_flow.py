"""Build → isolated installer → independent Verify, without subprocesses or external services."""

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from wf_composer import (
    build_checks,
    check_safety,
    dependency_install,
    environment_setup,
    git_ops,
    phase_quality,
)
from wf_composer.config import factory_preset


@pytest.fixture
def flow(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "task"
    root.mkdir()
    (root / ".git").touch()
    (root / "test_feature.py").write_text("def test_feature(): assert True\n")
    manifest = root / "pyproject.toml"
    cfg = factory_preset("fast")
    cfg["phases"]["verify"]["enabled"] = True
    cfg["phases"]["verify"]["settings"].update(checks=["test"], language="python")
    ctx = SimpleNamespace(
        phase="build", run_id="run", item={"id": "build-1"}, workspace=root, commands=[], config=cfg,
        engine=SimpleNamespace(store=object()), task={"id": "task", "worktree": str(root), "base_sha": "a" * 40},
        state={"phases": ["build", "verify"], "project_root": str(root.parent / "project")},
        data={}, check_workspace=lambda **kw: None, checkpoint=lambda *args: None,
    )
    prompts, installed, runs, bootstraps, receipts = [], {}, [], [], []
    declarations = []
    baseline = {}

    def ask(kind, prompt, actions, row):
        assert kind == "check_scope" and "isolated_checks" in actions
        prompts.append(row)
        return {"action": "isolated_checks"}

    def artifact(name, text):
        assert name == "dependencies.json"
        receipts.append(json.loads(text))
        path = root / ".wf-composer" / ctx.item["id"] / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path.relative_to(root).as_posix()

    ctx.ask, ctx.artifact = ask, artifact
    ctx.read = lambda name: ""

    def binding(store, task_id, run_id, workspace):
        assert (store, task_id, run_id, workspace) == (ctx.engine.store, "task", "run", root)

    def line(workspace, *args):
        assert workspace == root and args == ("ls-tree", ctx.task["base_sha"], "--", manifest.name)
        return "100644 blob abcd\tpyproject.toml"

    def git(workspace, *args):
        assert workspace == root and args == ("cat-file", "blob", "abcd")
        return SimpleNamespace(stdout=baseline["content"])

    def run(folder, argv, timeout=300):
        # Simulate the external tools. The real planner, inspection, permission checks,
        # profile adoption, wheel validation and report generation all run unchanged.
        output = "ok"
        if argv[1:4] == ["-I", "-m", "venv"]:
            env = Path(argv[-1])
            assert env.parent == root.parent and folder == root
            python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            python.parent.mkdir(parents=True)
            python.touch()
            (env / "pyvenv.cfg").write_text("include-system-site-packages = false\n")
            bootstraps.append(str(python))
        elif argv[1:4] == ["-I", "-m", "pip"]:
            assert argv[0] == bootstraps[-1]
            if "list" in argv:
                output = json.dumps([{"name": name, "version": version} for name, version in installed.items()])
            elif "--dry-run" in argv:
                pins = Path(argv[argv.index("--constraint") + 1]).read_text().splitlines()
                assert set(pins) == {name + "==" + version for name, version in installed.items()}
                name = argv[-1].partition(">=")[0]
                assert name in ("alpha", "beta") and name not in installed
                report = {"install": [{
                    "metadata": {"name": name, "version": "1.5"}, "requested": True,
                    "download_info": {
                        "url": f"https://files.pythonhosted.org/packages/{name}-1.5-py3-none-any.whl",
                        "archive_info": {"hashes": {"sha256": "a" * 64}},
                    },
                }]}
                Path(argv[argv.index("--report") + 1]).write_text(json.dumps(report))
            elif "--require-hashes" in argv:
                assert "--no-index" in argv and "--no-deps" in argv and "--only-binary=:all:" in argv
                frozen = Path(argv[argv.index("-r") + 1]).read_text()
                name = frozen.split()[0]
                assert name in ("alpha", "beta") and name not in installed
                installed[name] = "1.5"
            elif "install" in argv:
                # The initial venv must never install the edited manifest wholesale.
                assert argv[5:] in (["pytest"], ["pytest>=8"])
                installed["pytest"] = "8.0"
            else:
                assert "check" in argv
        elif argv[1] == "-c":
            assert argv[0] == bootstraps[-1] and "find_spec" in argv[2]
            output = json.dumps({"python": "3.12", "interpreter": argv[0], "packages": {}})
        elif argv[1:] == ["-m", "pytest"]:
            assert argv[0] == bootstraps[-1] and folder == root
            runs.append((ctx.phase, dict(installed)))
        else:
            pytest.fail(f"Unexpected command: {argv!r}")
        return {"argv": argv, "exit_code": 0, "output": output, "error": "", "truncated": False}

    monkeypatch.setattr(git_ops, "check_run_workspace", binding)
    monkeypatch.setattr(git_ops, "_line", line)
    monkeypatch.setattr(git_ops, "_git", git)
    monkeypatch.setattr(check_safety, "_check_env", lambda folder, signature, data: root.parent / signature[:18])
    monkeypatch.setattr(build_checks, "_run", run)
    monkeypatch.setattr(phase_quality, "_run", run)

    def save():
        manifest.write_text("[project]\ndependencies = " + json.dumps(declarations), encoding="utf-8")

    def prepare(existing=True):
        if existing:
            declarations.append("pytest>=8")
        save()
        baseline["content"] = manifest.read_bytes()
        check_safety.preflight(ctx)
        if existing:
            choice = ctx.state["check_choices"]["."]
            check_safety.isolated_test(ctx, choice["source"], choice, run)
        else:
            assert not ctx.state["check_choices"]

    def declare(name):
        declarations.append(name + ">=1")
        save()
        return {"purpose": "test", "project": ".", "install_dependency": {
            "package": name, "source": manifest.name, "reason": f"Needed by {name} integration",
        }}

    def verify():
        # Reload the state as a real phase transition does, without keeping object identities.
        ctx.state = json.loads(json.dumps(ctx.state))
        ctx.phase, ctx.item, ctx.data = "verify", {"id": "verify-1"}, {}
        check_safety.preflight(ctx)
        records = phase_quality._execute_check(ctx, "test", "python")
        assert len(records) == 1 and records[0]["exit_code"] == 0
        assert records[0]["environment"]["interpreter"] == bootstraps[0]

    return SimpleNamespace(ctx=ctx, prepare=prepare, declare=declare, verify=verify, prompts=prompts,
                           runs=runs, installed=installed, bootstraps=bootstraps, receipts=receipts,
                           manifest=manifest, declarations=declarations)


@pytest.mark.parametrize("existing", [True, False], ids=["existing-venv", "first-dependency"])
@pytest.mark.parametrize("packages", [("alpha",), ("alpha", "beta")])
def test_build_additions_survive_independent_verify(flow, existing, packages):
    flow.prepare(existing)
    for index, name in enumerate(packages, start=1):
        result = build_checks.run_check(flow.ctx, flow.declare(name))
        assert result["status"] == "passed", result
        assert result["installation"]["version"] == "1.5"
        assert len(flow.receipts[-1]) == index
        receipt = flow.receipts[-1][-1]
        assert receipt["package"] == name and receipt["new_declaration"]
        assert (receipt["phase"], receipt["attempt_id"], receipt["source"]) == ("build", "build-1", "pyproject.toml")
        assert receipt["digest"] == hashlib.sha256(flow.manifest.read_bytes()).hexdigest()
        assert receipt["versions"] == {name: "1.5"} and receipt["status"] == "installed"
        assert flow.ctx.state["check_declarations"]["."] == flow.declarations
        assert flow.runs[-1] == ("build", flow.installed)
    flow.verify()
    assert len(flow.bootstraps) == 1 and len(flow.prompts) == int(existing)
    assert [phase for phase, _ in flow.runs] == ["build"] * len(packages) + ["verify"]
    assert flow.runs[-1][1] == {"pytest": "8.0", **dict.fromkeys(packages, "1.5")}
    receipt_path = flow.ctx.workspace / flow.ctx.state["artifacts"][""]["dependencies.json"]
    assert json.loads(receipt_path.read_text(encoding="utf-8")) == flow.ctx.state["installed_dependencies"]


def test_reviewer_cannot_install_new_build_declaration(flow):
    flow.prepare()
    result = build_checks.reviewer_check(flow.ctx, flow.declare("alpha"))
    assert result["status"] == "unavailable"
    assert not flow.receipts and not flow.runs and flow.installed == {"pytest": "8.0"}
    assert flow.ctx.state["check_declarations"]["."] == ["pytest>=8"]


def test_venv_prepared_for_ci_dependency_before_first_manifest_edit(flow):
    flow.prepare(existing=False)
    item, = build_checks.discover(flow.ctx.workspace, "test", "python")
    environment_setup.ensure_choice(flow.ctx, item, build_checks._run)
    result = build_checks.run_check(flow.ctx, flow.declare("alpha"))
    assert result["status"] == "passed", result
    flow.verify()
    assert len(flow.bootstraps) == 1 and not flow.prompts
    assert flow.runs[-1] == ("verify", {"pytest": "8.0", "alpha": "1.5"})


def test_failed_initial_install_can_retry_without_adopting_an_uninstalled_package(flow, monkeypatch):
    flow.prepare(existing=False)
    request = flow.declare("alpha")
    run = build_checks._run

    def offline(folder, argv, timeout=300):
        if "--dry-run" in argv:
            return {"exit_code": 1, "output": "offline", "error": "", "truncated": False}
        return run(folder, argv, timeout)

    with monkeypatch.context() as patch:
        patch.setattr(build_checks, "_run", offline)
        assert build_checks.run_check(flow.ctx, request)["status"] == "unavailable"
    assert not flow.receipts and not flow.runs
    assert flow.ctx.state["check_declarations"]["."] == []
    result = build_checks.run_check(flow.ctx, request)
    assert result["status"] == "passed", result
    assert flow.ctx.state["check_declarations"]["."] == ["alpha>=1"]
    flow.verify()
    assert len(flow.bootstraps) == 1 and not flow.prompts
    assert flow.runs[-1] == ("verify", {"pytest": "8.0", "alpha": "1.5"})


def test_first_install_cannot_authorize_another_change_in_test_scope(flow):
    flow.prepare()
    proposal = flow.declare("alpha")
    (flow.ctx.workspace / "test_risky.py").write_text("import requests\nrequests.get('https://example.invalid')\n")
    result = build_checks.run_check(flow.ctx, proposal)
    assert result["status"] == "unavailable"
    assert not flow.receipts and not flow.runs and flow.installed == {"pytest": "8.0"}


@pytest.mark.parametrize("script", [False, True], ids=["local-binary", "script-requires-approval"])
def test_npm_installs_from_lock_and_respects_script_permissions(flow, monkeypatch, script):
    ctx = flow.ctx
    root = ctx.workspace
    ctx.config["phases"]["verify"]["settings"]["language"] = "javascript"
    base = {"scripts": {"test": "vitest run"}} if script else {}
    previous = {"package.json": base, "package-lock.json": {"lockfileVersion": 3, "packages": {"": base}}}
    for path, content in previous.items():
        (root / path).write_text(json.dumps(content))
    check_safety.preflight(ctx)
    manifest = {**base, "devDependencies": {"vitest": "^2.0.0"}}
    entry = {"version": "2.0.0", "resolved": "https://registry.npmjs.org/vitest/-/vitest-2.0.0.tgz",
             "integrity": "sha512-" + "A" * 86 + "=="}
    lock = {"lockfileVersion": 3, "packages": {"": manifest, "node_modules/vitest": entry}}
    (root / "package.json").write_text(json.dumps(manifest))
    (root / "package-lock.json").write_text(json.dumps(lock))
    calls = []

    def line(workspace, *args):
        assert workspace == root
        if args[0] == "ls-files":
            return ""
        assert args == ("ls-tree", ctx.task["base_sha"], "--", args[-1])
        return "100644 blob " + args[-1] + "\t" + args[-1]

    def git(workspace, *args, **kwargs):
        assert workspace == root
        if "check-ignore" in args:
            assert args[-1] == "node_modules/"
            return SimpleNamespace(returncode=0)
        assert args[:2] == ("cat-file", "blob")
        return SimpleNamespace(stdout=json.dumps(previous[args[-1]]).encode())

    def run(folder, argv, timeout=300):
        if argv[:3] == ["npm", "ci", "--ignore-scripts"]:
            assert not folder.is_relative_to(root)
            assert json.loads((folder / "package-lock.json").read_text()) == lock
            package = folder / "node_modules" / "vitest"
            package.mkdir(parents=True)
            (package / "package.json").write_text('{"name":"vitest","version":"2.0.0"}')
            calls.append("install")
        else:
            if script:
                assert calls[-1] == "approved" and argv == ["npm", "run", "test"]
            else:
                assert argv == ["npm", "exec", "--offline", "--yes=false", "--", "vitest", "run"]
            assert folder == root
            assert (root / "node_modules" / "vitest" / "package.json").is_file()
            calls.append(ctx.phase)
        return {"argv": argv, "exit_code": 0, "output": "ok", "error": "", "truncated": False}

    monkeypatch.setattr(git_ops, "_check_binding", lambda *args: ctx.task["base_sha"])
    monkeypatch.setattr(git_ops, "_line", line)
    monkeypatch.setattr(git_ops, "_git", git)
    monkeypatch.setattr(dependency_install, "_npm_command", lambda folder: ["npm"])
    monkeypatch.setattr(phase_quality.shutil, "which", lambda *args: None)
    monkeypatch.setattr(build_checks, "_run", run)
    monkeypatch.setattr(phase_quality, "_run", run)
    result = build_checks.run_check(ctx, {"purpose": "test", "install_dependency": {
        "package": "vitest", "source": "package-lock.json", "reason": "Run new unit tests",
    }})
    assert result["status"] == ("unavailable" if script else "passed"), result
    assert result["installation"]["status"] == "installed", result
    if script:
        assert calls == ["install"]

        def approve(kind, prompt, actions, item):
            assert kind == "register_test" and item["argv"] == ["npm", "run", "test"]
            assert ctx.phase == "verify" and "register" in actions
            calls.append("approved")
            return {"action": "register"}

        ctx.ask = approve
    receipt, = flow.receipts[-1]
    assert receipt["version"] == "2.0.0" and receipt["source"] == "package-lock.json"
    assert receipt["lock_digest"] == hashlib.sha256((root / "package-lock.json").read_bytes()).hexdigest()
    ctx.phase, ctx.item, ctx.data = "verify", {"id": "verify-1"}, {}
    check_safety.preflight(ctx)
    check, = phase_quality._execute_check(ctx, "test", "javascript")
    assert check["exit_code"] == 0 and calls == ["install", "approved" if script else "build", "verify"]
