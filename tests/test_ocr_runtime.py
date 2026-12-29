import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from wf_composer import check_safety, ocr_runtime


@pytest.mark.parametrize(("content", "version"), [
    ("FROM python:3.11-slim", "3.11"),
    ("FROM --platform=$TARGETPLATFORM python:3.11.9-slim AS build\nFROM python:3.11", "3.11"),
    ("FROM python:3.11\nFROM python:3.12", None),
    ("ARG VERSION=3.11\nFROM python:$VERSION-slim", None),
    ("FROM python:3.11\nFROM python:latest", None),
    ("FROM untrusted/python:3.11", None),
    ("# FROM python:3.11\nRUN echo python:3.12", None),
    ("FROM python:3.11; echo unsafe", None),
])
def test_literal_unambiguous_versions_only(tmp_path, content, version):
    assert ocr_runtime.docker_python(tmp_path) is None
    (tmp_path / "Dockerfile").write_text(content)
    assert ocr_runtime.docker_python(tmp_path) == version


def test_uses_local_installation_only(tmp_path, monkeypatch):
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    monkeypatch.setenv("PATH", str(tmp_path))
    assert Path(ocr_runtime.installed_python(tmp_path, version)).is_absolute()
    fake = tmp_path / "python.exe"
    fake.touch()
    monkeypatch.setattr(ocr_runtime, "_installed", lambda _: [fake, Path("python")])
    monkeypatch.setattr(ocr_runtime.subprocess, "run", lambda *a, **kw: pytest.fail("untrusted candidate"))
    with pytest.raises(ValueError, match="Python 3.11"):
        ocr_runtime.installed_python(tmp_path, "3.11")


def context(root, proof=True):
    folder = root / "ocr"
    (folder / "tests").mkdir(parents=True)
    (folder / "tests/test_main.py").write_text("def test_ok(): pass\n")
    (folder / "Dockerfile").write_text("FROM python:3.11-slim")
    (folder / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths=["tests"]\n')
    settings = {"language": "python", "checks": ["test"], "directory": "ocr"}
    return SimpleNamespace(workspace=root, phase="verify", commands=[], read=lambda _: "",
                           state={"phases": ["verify"], "factory": {"ocr_proof": proof}},
                           config={"phases": {"verify": {"settings": settings}}},
                           ask=lambda *_: {"action": "isolated_checks"}, checkpoint=lambda: None)


def select(ctx):
    check_safety.preflight(ctx)
    return ctx.state["check_choices"].get("ocr")


def test_approval_is_workspace_independent_and_version_specific(tmp_path):
    ctx = context(tmp_path / "one")
    first = select(ctx)
    assert first["docker_python"] == "3.11"
    assert first == select(context(tmp_path / "two"))
    assert select(context(tmp_path / "ordinary", proof=False)) is None
    first["signature"] = "previous-profile"
    second = select(ctx)
    assert second["environment_key"] == "previous-profile"
    (ctx.workspace / "ocr/Dockerfile").write_text("FROM python:3.12-slim")
    third = select(ctx)
    assert third["signature"] != second["signature"]
    assert "environment_key" not in third
    assert select(ctx) is third


def test_previous_unversioned_approval_keeps_existing_environment(tmp_path):
    ctx = context(tmp_path)
    choice = select(ctx)
    del choice["docker_python"]
    choice["signature"] = "legacy"
    refreshed = select(ctx)
    assert refreshed["environment_key"] == "legacy"
    assert "docker_python" not in refreshed
    assert select(ctx) is refreshed


def test_selected_interpreter_creates_venv_once_and_checks_reuse(tmp_path, monkeypatch):
    ctx = context(tmp_path)
    choice = select(ctx)
    env = tmp_path / "checks"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    monkeypatch.setattr(check_safety, "_check_env", lambda *_: env)
    monkeypatch.setattr(ocr_runtime, "installed_python", lambda root, v: "installed-" + v)
    commands = []

    def run(folder, argv, timeout):
        commands.append(argv)
        if "venv" in argv:
            python.parent.mkdir(parents=True)
            python.touch()
        return {"exit_code": 0, "output": "3.11\n" if "-S" in argv else "{}"}

    for _ in range(2):
        check_safety.isolated_test(ctx, choice["source"], choice, run)
    assert [cmd for cmd in commands if "venv" in cmd] == [["installed-3.11", "-I", "-m", "venv", str(env)]]
    assert sum("install" in cmd for cmd in commands) == 1
    (ctx.workspace / "ocr/Dockerfile").write_text("FROM python:3.14")
    with pytest.raises(ValueError, match="Dockerfile"):
        check_safety.isolated_test(ctx, choice["source"], choice, run)
