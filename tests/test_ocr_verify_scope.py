import sys
from types import SimpleNamespace

import pytest

from wf_composer import ocr_proof, phase_quality, verify_scope
from wf_composer.git_ops import _git, _line

PROJECT = "OCR-document-parser"
SOURCE = "src/ocr_platform/services/extraction_agent.py"
MODULE = "tests/services/test_profile_recovery.py"
NODE = MODULE + "::test_rtk_vision_http_recovery"
OTHER = "tests/test_other.py"
IGNORED = "tests/test_langfuse.py"
HEADER = """import pytest

from ocr_platform.services.extraction_agent import classify


def test_existing():
    assert classify(0) == 0
"""
NEW = """

@pytest.mark.parametrize("x", [0, 1])
def test_rtk_vision_http_recovery(x):
    assert classify(x) == x
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def freeze(ctx, request):
    _git(ctx.workspace, "add", "-A")
    request["tree"] = ctx.state["snapshot"]["tree"] = _line(ctx.workspace, "write-tree")


@pytest.fixture
def ocr(tmp_path):
    root = tmp_path.resolve()
    _git(root, "init", "-q")
    folder = root / PROJECT
    write(folder / "pyproject.toml", '[tool.pytest.ini_options]\ntestpaths=["tests"]\n[tool.ruff]\n')
    write(folder / SOURCE, "def classify(x):\n    return 0\n")
    write(folder / "src/ocr_platform/old.py", "import os\n")
    write(folder / MODULE, HEADER)
    write(folder / OTHER, "def test_other():\n    pass\n")
    write(folder / IGNORED, "raise AssertionError\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    snapshot = {"head": _line(root, "rev-parse", "HEAD")}
    write(folder / SOURCE, "def classify(x):\n    if x:\n        return 1\n    return 0\n")
    write(folder / MODULE, HEADER + NEW)
    write(root / "docs/wiki/DOCUMENT_PROCESSING_SCENARIOS.md", "Example")
    source = {"cwd": PROJECT, "argv": ["python", "-m", "pytest"], "risks": [IGNORED]}
    choice = {"runner": None, "signature": "approved", "source": source, "ignored": [IGNORED]}
    settings = {"language": "python", "directory": PROJECT, "checks": ["test", "lint"]}
    ctx = SimpleNamespace(phase="verify", item={}, data={}, workspace=root, commands=[],
                          config={"phases": {"verify": {"settings": settings}}},
                          state={"factory": {"ocr_proof": True}, "snapshot": snapshot,
                                 "phases": ["build", "verify"], "check_choices": {PROJECT: choice}},
                          check_workspace=lambda **kw: None)
    request = {"project": PROJECT, "files": [NODE, OTHER]}
    freeze(ctx, request)
    return ctx, request


def test_scoped_execution_keeps_ocr_evidence_and_lints_every_changed_python_file(ocr, monkeypatch):
    pytest.importorskip("coverage")
    pytest.importorskip("ruff")
    ctx, request = ocr
    verify_scope.prepare_verification(ctx, {"verify_scope": request})
    assert "verify_scope" not in ctx.state

    def isolated(ctx, item, choice, run):
        assert item["argv"] == choice["source"]["argv"]
        return [sys.executable, "-m", "pytest", "--ignore=" + IGNORED], {}

    monkeypatch.setattr(phase_quality, "isolated_test", isolated)
    monkeypatch.setattr(phase_quality, "_python_tool", lambda *_: sys.executable)
    test, = phase_quality._execute_check(ctx, "test", "python")
    assert test["exit_code"] == 0, test["output"]
    proof = test["branch_report"]
    ocr_proof.validate(proof, ctx.state["snapshot"])
    assert proof["excluded"] == [IGNORED]
    assert proof["command"][-2:] == [NODE, OTHER]
    assert set(proof["passed"]) == {NODE + "[0]", NODE + "[1]", OTHER + "::test_other"}
    assert len(proof["evidence"]) == 2
    lint, = phase_quality._execute_check(ctx, "lint", "python")
    assert lint["exit_code"] == 0, lint["output"]
    assert lint["cwd"] == test["cwd"] == PROJECT
    assert lint["argv"][1:] == ["-m", "ruff", "check", "--no-fix", "--", SOURCE, MODULE]
    ctx.item, ctx.data = {}, {}
    full, = phase_quality._execute_check(ctx, "lint", "python")
    assert full["argv"][-1] == "." and "scope" not in full
    assert full["exit_code"] == 1 and "old.py" in full["output"]


def test_shared_fixture_requires_whole_module(ocr):
    ctx, request = ocr
    write(ctx.workspace / PROJECT / MODULE, HEADER + NEW + "\n@pytest.fixture\ndef offline_router(): pass\n")
    freeze(ctx, request)
    with pytest.raises(ValueError, match="entire test module"):
        verify_scope.select(ctx, request)
    request["files"] = [MODULE]
    scope = verify_scope.select(ctx, request)
    assert scope["files"] == [MODULE]
    assert scope["changed"] == [SOURCE, MODULE]


def test_reject_partial_or_invalid_selection(ocr):
    ctx, request = ocr
    write(ctx.workspace / PROJECT / "tests/test_untracked.py", "def test_extra(): pass\n")
    with pytest.raises(ValueError, match="frozen Verify tree"):
        verify_scope.select(ctx, dict(request, files=[MODULE, "tests/test_untracked.py"]))
    (ctx.workspace / PROJECT / "tests/test_untracked.py").unlink()
    for fields in ([OTHER], [MODULE + "::test_existing"], [NODE + "[0]"], [NODE + "::more"],
                   [NODE, IGNORED], [NODE, "--collect-only"], ["../" + MODULE], [NODE, MODULE],
                   [str(ctx.workspace / PROJECT / MODULE)], [NODE, MODULE + "::test_unknown"]):
        with pytest.raises(ValueError):
            verify_scope.select(ctx, dict(request, files=fields))
    write(ctx.workspace / PROJECT / MODULE, HEADER.replace("== 0", "== 1") + NEW)
    freeze(ctx, request)
    with pytest.raises(ValueError, match="every changed pytest function"):
        verify_scope.select(ctx, request)
    request["files"].append(MODULE + "::test_existing")
    assert verify_scope.select(ctx, request)["files"] == request["files"]


@pytest.mark.parametrize("path", ["other/src/ocr_platform/a.py", PROJECT + "/src/other/a.py",
                                  PROJECT + "/pytest.ini", PROJECT + "/tests/conftest.py",
                                  PROJECT + "/tests/test_new.py", PROJECT + "/" + IGNORED])
def test_foreign_or_unselected_changes_block_scope(ocr, path):
    ctx, request = ocr
    write(ctx.workspace / path, "# changed\n")
    freeze(ctx, request)
    with pytest.raises(ValueError):
        verify_scope.select(ctx, request)


def test_approval_and_snapshot_are_required(ocr):
    ctx, request = ocr
    settings = ctx.config["phases"]["verify"]["settings"]
    choice = ctx.state["check_choices"][PROJECT]
    scope = verify_scope.select(ctx, request)
    for argv in (["py", "-m", "pytest"], ["py", "runner.py"], ["py", "-m", "pytest", "-k", "x"]):
        with pytest.raises(ValueError):
            verify_scope.scoped_argv(scope, "test", argv)
    for obj, change in [(request, {"tree": "stale"}), (settings, {"directory": "."}),
                        (settings, {"checks": ["test"]}), (choice, {"runner": "runner.py"}),
                        (choice, {"ignored": []}), (ctx.state["factory"], {"ocr_proof": False}),
                        (ctx.state, {"phases": ["verify"]}), (ctx.item, {"active_check": "lint"})]:
        original = obj.copy()
        obj.update(change)
        with pytest.raises(ValueError):
            verify_scope.select(ctx, request)
        obj.clear()
        obj.update(original)

    def changed():
        raise ValueError("workspace changed")
    ctx.check_workspace = changed
    with pytest.raises(ValueError, match="workspace changed"):
        verify_scope.select(ctx, request)
