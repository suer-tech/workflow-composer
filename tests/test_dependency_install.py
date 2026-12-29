"""Exercise the dependency tool with fake Git objects and pip, without a network."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from wf_composer import dependency_install as deps


@pytest.fixture
def install(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "task"
    env = tmp_path.resolve() / "venv"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python.parent.mkdir(parents=True)
    python.touch()
    (env / "pyvenv.cfg").write_text("include-system-site-packages = false\n")
    (env / "ready").touch()
    item = {"language": "python", "cwd": "service"}
    choice = {"signature": "1"*64, "runner": None}
    ctx = SimpleNamespace(workspace=root, task={"base_sha": "a"*40},
                          state={"check_choices": {"service": choice}})
    monkeypatch.setattr(deps.check_safety, "environment_path", lambda ctx, choice: env)
    calls = []

    def invoke(source="service/addon/Dockerfile", manifest="RUN pip install demo-lib==1.0",
               *, fields=None, modified=None, missing=False, installed=None, fail=None, allow_new=False,
               expected_new=None, wheel_case=None):
        path = root / source
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(modified or manifest, encoding="utf-8")
        base = ctx.task["base_sha"]

        def line(folder, *args):
            assert folder == root and args == ("ls-tree", base, "--", source)
            return "" if missing else "100644 blob abcd\t" + source

        def git(folder, *args, **kwargs):
            if "check-ignore" in args:
                return SimpleNamespace(returncode=1)
            assert folder == root and args == ("cat-file", "blob", "abcd")
            return SimpleNamespace(stdout=manifest.encode())

        packages = installed or [{"name": "other", "version": "1.2"}]

        def run(folder, argv, timeout):
            assert folder == env and argv[0] == str(python)
            assert argv[1:4] == ["-I", "-m", "pip"]
            assert "--require-virtualenv" in argv and "--isolated" in argv
            action = next(s for s in ("list", "install", "check") if s in argv)
            calls.append(action)
            if action == fail:
                return {"exit_code": 1, "output": "error token=hidden\nhttps://internal.example/path", "error": ""}
            if action == "install" and allow_new:
                if "--dry-run" in argv:
                    wheel = {"metadata": {"name": "demo-lib", "version": "1.0"}, "requested": True,
                             "download_info": {"url": "https://files.pythonhosted.org/packages/demo_lib-1.0-py3-none-any.whl",
                                               "archive_info": {"hashes": {"sha256": "a" * 64}}}}
                    if wheel_case == "foreign":
                        wheel["download_info"]["url"] = "https://example.invalid/packages/demo_lib-1.0-py3-none-any.whl"
                    if wheel_case == "changed":
                        path.write_text("demo-lib==2.0")
                    if wheel_case == "hash":
                        wheel["download_info"]["archive_info"]["hashes"]["sha256"] = "bad"
                    if wheel_case == "version":
                        wheel["metadata"]["version"] = "2"
                    if wheel_case == "direct":
                        wheel["is_direct"] = True
                    Path(argv[argv.index("--report") + 1]).write_text(json.dumps({"install": [wheel]}))
                else:
                    assert {"--no-index", "--only-binary=:all:", "--no-deps", "--require-hashes"} <= set(argv)
                    frozen = Path(argv[argv.index("-r") + 1]).read_text()
                    assert frozen == "demo-lib @ https://files.pythonhosted.org/packages/demo_lib-1.0-py3-none-any.whl --hash=sha256:" + "a" * 64
                    packages.append({"name": "demo-lib", "version": "1.0"})
                    if wheel_case == "replace":
                        packages[0]["version"] = "2"
                return {"exit_code": 0, "output": ""}
            if action == "install":
                assert argv[-2:] == ["--", "demo-lib==1.0"]
                assert "--only-binary=:all:" in argv
                assert Path(argv[argv.index("--constraint")+1]).read_text() == "other==1.2"
            out = json.dumps(packages) if action == "list" else "OK"
            return {"exit_code": 0, "output": out, "error": ""}

        monkeypatch.setattr(deps.git_ops, "_line", line)
        monkeypatch.setattr(deps.git_ops, "_git", git)
        proposal = {"package": "demo_lib", "reason": "Missing dependency in nested service", "source": source}
        proposal.update(fields or {})
        if expected_new is not None:
            assert deps.new_declaration(ctx, item, proposal) is expected_new
        return deps.install_dependency(ctx, item, choice, proposal, run, allow_new=allow_new)

    return SimpleNamespace(invoke=invoke, calls=calls, env=env, ctx=ctx, item=item, root=root, choice=choice)


def _build(ctx, monkeypatch):
    root = ctx.workspace
    root.mkdir(exist_ok=True)
    (root / ".git").touch()
    ctx.task.update(id="task", worktree=str(root))
    ctx.state.update(phases=["build", "verify"], project_root=str(root.parent / "project"))
    ctx.phase, ctx.run_id = "build", "run"
    ctx.engine = SimpleNamespace(store=object())

    def check(store, task, run_id, workspace):
        assert store is ctx.engine.store and workspace == root
        if (task, run_id) != ("task", "run"):
            raise ValueError("Wrong task")

    monkeypatch.setattr(deps.git_ops, "check_run_workspace", check)


@pytest.fixture
def build(install, monkeypatch):
    _build(install.ctx, monkeypatch)
    install.item["argv"] = ["python", "-m", "pytest"]
    return install


@pytest.mark.parametrize("filename, base, current", [
    ("requirements.txt", "other", "other\ndemo-lib"),
    ("requirements/dev.in", "", "demo-lib>=0.5,<2"),
    ("pyproject.toml", "[project]", '[project]\ndependencies=["demo-lib==1.0"]'),
    ("pyproject.toml", "[project]", '[project.optional-dependencies]\ntest=["demo-lib==1.0"]'),
])
def test_new_declared_python_is_frozen_before_install(build, filename, base, current):
    result = build.invoke("service/" + filename, base, modified=current, missing=not base,
                          allow_new=True, expected_new=True)
    assert result["status"] == "installed", result
    assert result["version"] == "1.0" and result["new_declaration"] and len(result["digest"]) == 64
    assert result["source"] == "service/" + filename
    assert build.calls == ["list", "install", "install", "list", "check"]


@pytest.mark.parametrize("source, before, after", [
    ("service/requirements.txt", "demo-lib==2", "demo-lib==1"),
    ("service/requirements.txt", "other", "demo-lib==1"),
    ("service/requirements.txt", "demo-lib==1", "demo-lib==1"),
    ("service/requirements.txt", "", "demo-lib @ file://local"),
    ("service/requirements.txt", "", "demo-lib==1\n--index-url https://example.invalid"),
    ("service/requirements.txt", "", "demo-lib==1\nother @ https://example.invalid"),
    ("service/requirements.txt", "", "demo-lib==1\ndemo_lib==2"),
    ("service/pyproject.toml", "", '[project]\ndependencies=["demo-lib"]\n[tool.uv.sources]\ndemo-lib={path="../foo"}'),
    ("service/Dockerfile", "", "RUN pip install demo-lib==1"),
    (".github/workflows/test.yml", "", "jobs:\n  x:\n    steps:\n    - run: pip install demo-lib"),
    ("somewhere/requirements.txt", "", "demo-lib"),
])
def test_changed_sources_do_not_authorize_unrelated_packages(build, source, before, after):
    result = build.invoke(source, before, modified=after, allow_new=True, expected_new=False)
    assert result["status"] == "blocked" and not build.calls


@pytest.mark.parametrize("case", ["phase", "disabled", "workspace", "run", "task", "without_permission"])
def test_build_worktree_and_permission_are_mandatory(build, case):
    if case == "phase":
        build.ctx.phase = "verify"
    if case == "disabled":
        build.ctx.state["phases"] = ["verify"]
    if case == "workspace":
        build.ctx.state["project_root"] = str(build.root)
    if case == "run":
        build.ctx.run_id = "another"
    if case == "task":
        build.ctx.task["id"] = "other"
    result = build.invoke("service/requirements.txt", "other", modified="other\ndemo-lib",
                          allow_new=case != "without_permission")
    assert result["status"] == "blocked" and not build.calls


@pytest.mark.parametrize("case", ["hash", "foreign", "direct", "version", "changed", "replace"])
def test_new_python_checks_source_and_versions(build, case):
    result = build.invoke("service/requirements.txt", "other", modified="other\ndemo-lib",
                          wheel_case=case, allow_new=True, expected_new=True)
    assert result["status"] in ("failed", "blocked")
    if case != "replace":
        assert build.calls == ["list", "install"]  # only the dry run


@pytest.mark.parametrize("source, manifest", [
    ("service/addon/Dockerfile", "FROM python:3.11\nRUN pip install --no-cache-dir " + chr(92)
     + "\n  'other>=1' " + chr(92) + "\n  'demo-lib==1.0'\n"),
    ("service/Dockerfile.dev", "RUN python3 -m pip install demo-lib==1.0"),
    ("service/requirements-dev.txt", "other>=1\ndemo-lib==1.0  # dependency"),
    ("requirements/tests.in", "demo-lib==1.0"),
    ("pyproject.toml", '[project]\ndependencies=["demo-lib==1.0"]'),
    ("service/pyproject.toml", '[project.optional-dependencies]\ndev=["demo-lib==1.0"]'),
    ("service/pyproject.toml", '[dependency-groups]\nci=["demo-lib==1.0"]'),
    ("service/pyproject.toml", '[tool.uv]\ndev-dependencies=["demo-lib==1.0"]'),
    ("service/pyproject.toml", '[tool.pdm.dev-dependencies]\ntest=["demo-lib==1.0"]'),
    ("service/pyproject.toml", '[tool.poetry.group.dev.dependencies]\ndemo-lib="1.0"'),
    ("service/Pipfile", '[dev-packages]\ndemo-lib="==1.0"'),
    ("service/tox.ini", '[testenv:unit]\ndeps =\n    demo-lib==1.0'),
    ("service/setup.cfg", '[options.extras_require]\ntest =\n    demo-lib==1.0'),
    (".github/workflows/ocr-ops-ci.yml", (
        "jobs:\n  validate:\n    steps:\n    - name: Install\n"
        "      run: python -m pip install -e 'OCR-document-parser[dev]' openai-codex==0.154.0 demo-lib==1.0")),
    (".gitlab-ci.yml", "test:\n  script:\n    - pip install demo-lib==1.0"),
    ("azure-pipelines.yaml", "steps:\n- script: python3 -m pip install demo-lib==1.0"),
])
def test_install_from_base_declaration(install, source, manifest):
    result = install.invoke(source, manifest)
    assert result["status"] == "installed"
    assert result["package"] == "demo-lib" and result["requirement"] == "demo-lib==1.0"
    assert install.calls == ["list", "install", "check"]


@pytest.mark.parametrize("kwargs", [
    {"missing": True}, {"modified": "RUN pip install demo-lib==1.1"},
    {"fields": {"source": "../Dockerfile"}}, {"fields": {"source": "/tmp/Dockerfile"}},
    {"fields": {"source": "C:/outside/Dockerfile"}}, {"fields": {"package": "demo-lib==1"}},
    {"fields": {"package": "--upgrade"}}, {"fields": {"package": "unknown"}},
    {"fields": {"reason": ""}}, {"fields": {"argv": ["arbitrary"]}},
    {"manifest": "RUN pip install demo-lib==$VERSION"},
    {"manifest": "RUN pip install demo-lib==1.0 && echo OK"},
    {"manifest": "RUN pip install --index-url https://example.invalid demo-lib==1.0"},
    {"manifest": "RUN echo pip install demo-lib==1.0"},
    {"manifest": "RUN pip install demo-lib==1.0 demo-lib==2.0"},
    {"source": "requirements.txt", "manifest": "demo-lib @ file://relative"},
    {"source": "requirements.txt", "manifest": "demo-lib --index-url=https://example.invalid"},
    {"source": "requirements.txt", "manifest": "--extra-index-url https://example.invalid\ndemo-lib==1.0"},
    {"source": "README.md", "manifest": "demo-lib==1.0"},
])
def test_only_literal_unchanged_requirements(install, kwargs):
    assert install.invoke(**kwargs)["status"] == "blocked"
    assert install.calls == []


@pytest.mark.parametrize("command", [
    "echo pip install demo-lib==1.0", "python -m pip install --index-url https://example.invalid demo-lib==1.0",
    "pip install demo-lib==$VERSION", "pip install demo-lib==1.0 && echo ok",
    "pip install -e git+https://example.invalid demo-lib==1.0", "pip install -e ../other demo-lib==1.0",
    "pip install 'demo-lib @ file://relative'", "pip install demo-lib==1.0\npip install demo-lib==2.0",
    "cat <<EOF\npip install demo-lib==1.0\nEOF", "pip install -e 'demo-lib[dev]'",
])
def test_ci_never_interprets_dynamic_or_ambiguous_commands(install, command):
    manifest = "jobs:\n  unit:\n    steps:\n    - run: |\n        " + command.replace("\n", "\n        ")
    assert install.invoke(".github/workflows/ci.yml", manifest)["status"] == "blocked"
    assert install.calls == []


@pytest.mark.parametrize("manifest", [
    "jobs:\n  unit:\n    steps:\n    - run: pip install demo-lib==1.0\n      run: pip install other",
    "jobs:\n  unit:\n    steps:\n    - run: &cmd pip install demo-lib==1.0\n    - run: *cmd",
    "jobs:\n  unit:\n    steps:\n    - name: pip install demo-lib==1.0\n      run: echo ok",
    "jobs:\n  unit:\n    steps:\n    - uses: actions/example\n      run: pip install demo-lib==1.0",
])
def test_ci_rejects_ambiguous_workflows(install, manifest):
    assert install.invoke(".github/workflows/ci.yml", manifest)["status"] == "blocked"
    assert install.calls == []


def test_ci_must_be_in_unchanged_project_workflow(install):
    manifest = "jobs:\n  unit:\n    steps:\n    - run: pip install demo-lib==1.0"
    assert install.invoke(".github/workflows/ci.yml", manifest, modified=manifest + "\n# edited")["status"] == "blocked"
    assert install.invoke("samples/.github/workflows/ci.yml", manifest)["status"] == "blocked"
    assert install.invoke("docs/ci.yml", manifest)["status"] == "blocked"
    assert install.calls == []


def test_denies_links_changed_scope_and_global_interpreter(install):
    install.root.mkdir()
    outside = install.root.parent / "outside"
    outside.touch()
    (install.root / "Dockerfile").hardlink_to(outside)
    assert install.invoke("Dockerfile")["status"] == "blocked"
    install.ctx.state["check_choices"].clear()
    assert install.invoke()["status"] == "blocked"
    install.ctx.state["check_choices"]["service"] = install.choice
    (install.env / "pyvenv.cfg").write_text("include-system-site-packages = true")
    assert install.invoke()["status"] == "blocked"
    assert install.calls == []


def test_never_replace_existing_package(install):
    assert install.invoke(installed=[{"name":"Demo.Lib", "version":"2.0"}])["status"] == "blocked"
    assert install.calls == ["list"]


@pytest.mark.parametrize("fail", ["list", "install", "check"])
def test_pip_failure_reported_without_secrets(install, fail):
    result = install.invoke(fail=fail)
    assert result["status"] == "failed"
    assert "hidden" not in result["output"] and "internal.example" not in result["output"]
    assert install.calls[-1] == fail


@pytest.fixture
def node(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "task"
    folder = root / "frontend"
    folder.mkdir(parents=True)
    (root / ".git").touch()
    ctx = SimpleNamespace(workspace=root, task={"worktree":str(root), "base_sha":"a"*40},
                          state={"project_root":str(root.parent / "project")})
    item = {"language": "javascript", "cwd": "frontend", "argv": ["npm", "run", "test"]}
    proposal = {"package": "@tools/checker", "source": "frontend/package-lock.json", "reason": "Missing binary"}
    manifest = {"devDependencies":{"@tools/checker":"^1.0.0"}, "scripts":{"postinstall":"forbidden"}}
    entry = {"version": "1.0.0", "resolved": "https://registry.npmjs.org/@tools/checker/-/checker-1.0.0.tgz",
                 "integrity": "sha512-" + "A"*86 + "=="}
    lock = {"lockfileVersion":3, "packages":{"":manifest,"node_modules/@tools/checker":entry}}
    data = SimpleNamespace(calls=[], ignored=True, proposal=proposal, item=item, ctx=ctx, manifest=manifest,
                           entry=entry, lock=lock, modules=folder/"node_modules", folder=folder)
    baseline = {}

    def line(workspace, *args):
        assert workspace == root
        if args[0]=="ls-files":
            return ""
        key = args[-1]
        assert args == ("ls-tree", ctx.task["base_sha"], "--", key)
        return "100644 blob " + key + "\t" + key

    def git(workspace, *args, **kwargs):
        assert workspace == root
        if "check-ignore" in args:
            assert args == ("--no-literal-pathspecs", "check-ignore", "-q", "--", "frontend/node_modules/")
            return SimpleNamespace(returncode=0 if data.ignored else 1)
        return SimpleNamespace(stdout=baseline[args[-1]])

    monkeypatch.setattr(deps.git_ops, "_check_binding", lambda *args: None)
    monkeypatch.setattr(deps.git_ops, "_git", git)
    monkeypatch.setattr(deps.git_ops, "_line", line)
    monkeypatch.setattr(deps, "_npm_command", lambda root:["npm"])

    def invoke(*, modified=None, fail=False, race=False, allow_new=False, change_manifest=False):
        for name, obj in (("package.json", manifest), ("package-lock.json", lock)):
            if not allow_new:
                baseline["frontend/"+name] = json.dumps(obj).encode()
            (folder/name).write_bytes(b"{}" if modified == name else json.dumps(obj).encode())

        def run(stage, argv, timeout):
            data.calls.append(argv)
            assert not stage.is_relative_to(root)
            assert argv[:3]==["npm", "ci", "--ignore-scripts"] and "--no-audit" in argv
            assert "--registry=https://registry.npmjs.org/" in argv
            assert json.loads((stage/"package-lock.json").read_text())["packages"] == lock["packages"]
            if fail:
                return {"exit_code":1, "output":"error token=private"}
            if race:
                data.modules.mkdir()
                (data.modules/"existing").touch()
            if change_manifest:
                (folder / "package.json").write_text("{}")
            module = stage / "node_modules/@tools/checker"
            module.mkdir(parents=True)
            (module/"package.json").write_text('{"name":"@tools/checker","version":"1.0.0"}')
            for name in manifest.get("dependencies", {}):
                module = stage / "node_modules" / name
                module.mkdir(parents=True)
                (module / "package.json").write_text(json.dumps({"name": name, "version": "2.0.0"}))
            return {"exit_code":0, "output":""}

        return deps.install_dependency(ctx,item,None,proposal,run,allow_new=allow_new)

    data.invoke = invoke
    return data


@pytest.mark.parametrize("version", [2,3])
def test_npm_clean_install_uses_isolated_locked_graph(node, version):
    node.lock["lockfileVersion"] = version
    result = node.invoke()
    assert result["status"]=="installed" and result["requirement"]=="@tools/checker@1.0.0"
    assert (node.modules/"@tools/checker/package.json").is_file()
    assert node.invoke()["status"]=="blocked" and len(node.calls)==1


@pytest.mark.parametrize("case", ["changed", "manifest", "other", "linked", "registry", "integrity",
                                  "external", "undeclared", "unignored", "location", "other-manager",
                                  "local", "nested", "existing"])
def test_npm_rejects_untrusted_inputs(node, case):
    if case=="other":
        node.proposal["source"]="package-lock.json"
    elif case=="linked":
        node.entry["link"]=True
    elif case=="registry":
        node.entry["resolved"]="https://example.invalid/injected.tgz"
    elif case=="integrity":
        del node.entry["integrity"]
    elif case=="external":
        node.manifest["dependencies"]={"foo":"file:../project"}
    elif case=="undeclared":
        node.proposal["package"]="new-tool"
    elif case=="unignored":
        node.ignored=False
    elif case=="location":
        node.ctx.state["project_root"]=node.ctx.task["worktree"]
    elif case=="other-manager":
        node.item["argv"]=["pnpm","test"]
    elif case=="local":
        node.entry["resolved"]="file:../local"
    elif case=="nested":
        node.lock["packages"]["node_modules/@tools/checker/node_modules/injected"]=dict(node.entry,resolved="file:bad")
    elif case=="existing":
        node.modules.mkdir()
    changed = {"changed":"package-lock.json","manifest":"package.json"}.get(case)
    assert node.invoke(modified=changed)["status"]=="blocked"
    assert not node.calls


def test_npm_failure_does_not_replace_modules(node):
    result=node.invoke(fail=True)
    assert result["status"]=="failed" and "private" not in result["output"] and not node.modules.exists()
    assert node.invoke(race=True)["status"]=="blocked"
    assert (node.modules/"existing").is_file()
    assert not (node.modules/"@tools").exists()


def _add_node_dependency(node, name):
    node.proposal["package"] = name
    node.manifest.setdefault("dependencies", {})[name] = "^2.0.0"
    node.lock["packages"]["node_modules/" + name] = {
        "version": "2.0.0", "integrity": "sha512-" + "A" * 86 + "==",
        "resolved": f"https://registry.npmjs.org/{name}/-/{name}-2.0.0.tgz",
    }


@pytest.fixture
def managed(node, monkeypatch):
    _build(node.ctx, monkeypatch)
    assert node.invoke()["status"] == "installed"
    _add_node_dependency(node, "demo")
    return node


def test_managed_npm_updates_only_after_new_direct_declaration(managed):
    result = managed.invoke(allow_new=True)
    assert result["status"] == "installed", result
    assert result["version"] == "2.0.0" and result["source"] == "frontend/package-lock.json"
    assert result["new_declaration"] and len(result["lock_digest"]) == 64
    assert (managed.modules / "demo/package.json").is_file()
    assert (managed.modules / "@tools/checker/package.json").is_file()
    _add_node_dependency(managed, "third")
    assert managed.invoke(allow_new=True)["status"] == "installed"
    assert (managed.modules / "third/package.json").is_file()


@pytest.mark.parametrize("case", ["changed", "failed", "race", "other-run", "extra", "existing-version",
                                  "stale-lock", "foreign", "unmanaged", "unrelated", "local"])
def test_npm_never_replaces_unowned_or_changed_modules_or_revises_versions(managed, case):
    extra = managed.modules / "user-file"
    if case == "changed":
        extra.write_text("unchanged")
    if case == "other-run":
        managed.ctx.run_id = "another"
    if case == "extra":
        _add_node_dependency(managed, "another")
    if case == "existing-version":
        managed.entry.update(version="1.0.1", resolved="https://registry.npmjs.org/@tools/checker/-/checker-1.0.1.tgz")
    if case == "stale-lock":
        managed.lock["packages"][""] = {"devDependencies": managed.manifest["devDependencies"]}
    if case == "foreign":
        managed.lock["packages"]["node_modules/demo"]["resolved"] = "https://example.invalid/demo.tgz"
    if case == "unmanaged":
        managed.ctx.state.pop("managed_npm")
    if case == "unrelated":
        _add_node_dependency(managed, "another")
        managed.manifest["dependencies"].pop("another")
        managed.proposal["package"] = "demo"
    if case == "local":
        managed.manifest["dependencies"]["demo"] = "file:../project"
    result = managed.invoke(allow_new=True, fail=case == "failed", change_manifest=case == "race")
    assert result["status"] in ("failed", "blocked")
    assert len(managed.calls) == (2 if case in ("failed", "race") else 1)
    assert not (managed.modules / "demo").exists()
    assert (managed.modules / "@tools/checker/package.json").is_file()
    if case == "changed":
        assert extra.read_text() == "unchanged"
