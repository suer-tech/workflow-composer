"""Use a subprocess because Python audit hooks live until process exit."""
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from wf_composer import build_checks, ocr_proof_runner, phase_quality


def test_offline_asyncio_allows_only_the_stdlib_socketpair():
    check = r"""
import asyncio
import runpy
import socket
import sys

guard = runpy.run_path(sys.argv[1])["offline"]
sys.addaudithook(guard)

async def exercise():
    await asyncio.sleep(0)
    return True

assert asyncio.run(exercise())
left, right = socket.socketpair()
with left, right:
    left.sendall(b"x")
    assert right.recv(1) == b"x"

def _fallback_socketpair():
    # Even a real loopback listener and identical local names cannot grant
    # application code permission to connect. No packets are sent here.
    with socket.socket() as lsock, socket.socket() as csock:
        lsock.bind(("127.0.0.1", 0))
        lsock.listen()
        addr, port = lsock.getsockname()
        for endpoint in ((addr, port), ("::1", port), ("192.0.2.1", port)):
            try:
                sys.audit("socket.connect", csock, endpoint)
            except PermissionError:
                continue
            raise AssertionError(endpoint)

_fallback_socketpair()
"""
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-c", check, str(Path(ocr_proof_runner.__file__).resolve())],
        capture_output=True, text=True, timeout=20,
    )
    assert proc.returncode == 0, proc.stderr


def _context(root, monkeypatch):
    settings = {"language": "python", "checks": ["test"]}
    config = {"phases": {"verify": {"enabled": True, "settings": settings}}}
    (root / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths=["tests"]\n')
    (root / "tests").mkdir()
    (root / "tests/test_sample.py").write_text("""
import importlib.util
import os
from pathlib import Path
import sys
import pytest

def test_offline(pytestconfig):
    assert os.environ["OCR_ROUTER_AI_API_KEY"] == "offline-test-placeholder"
    assert os.environ["OCR_DATABASE_URL"] == "sqlite://"
    assert os.environ["LANGFUSE_TRACING_ENABLED"] == "false"
    assert not Path(os.environ["OCR_STORAGE_DIR"]).is_relative_to(Path.cwd())
    assert pytestconfig.option.maxfail == 1 and pytestconfig.option.tbstyle == "short"
    assert "coverage" not in sys.modules
    with pytest.raises(PermissionError):
        sys.audit("socket.connect", None, ("127.0.0.1", 1))

if importlib.util.find_spec("pytest_asyncio"):
    @pytest.mark.asyncio
    async def test_async():
        import asyncio
        await asyncio.sleep(0)
""")
    (root / "tests/test_other.py").write_text("def test_other(): assert False\n")
    row, = build_checks.inspect(root, config, [])
    choice = {"source": row, "runner": None, "ignored": []}
    state = {"factory": {"ocr_proof": True}, "phases": ["build", "verify"], "check_choices": {".": choice}}
    monkeypatch.setattr(phase_quality, "isolated_test", lambda *_: (
        [sys.executable, "-m", "pytest", "--ignore=tests/test_excluded.py"], {}))
    return SimpleNamespace(workspace=root, state=state, phase="build", config=config, commands=[],
                           check_workspace=lambda **kw: None, read=lambda _: "")


def test_ocr_advisory_uses_verify_environment_without_proof(tmp_path, monkeypatch):
    ctx = _context(tmp_path, monkeypatch)
    calls = []

    def run(folder, argv, timeout):
        calls.append((argv, timeout))
        return phase_quality._run(folder, argv, timeout)

    monkeypatch.setattr(build_checks, "_run", run)
    args = {"purpose": "test", "files": ["tests/test_sample.py"]}
    result = build_checks.run_check(ctx, args)
    assert result["status"] == "passed", result
    assert calls == [([sys.executable, "-I", "-B", ocr_proof_runner.__file__, "--advisory",
                       "--ignore=tests/test_excluded.py", "tests/test_sample.py"], 1200)]
    assert not any(tmp_path.rglob("branch-report*"))
    assert not any(tmp_path.rglob(".coverage*"))
    assert not (tmp_path / ".pytest_cache").exists()


def test_reviewer_respects_explicit_timeout_and_non_ocr_uses_original_command(tmp_path, monkeypatch):
    ctx = _context(tmp_path, monkeypatch)
    ctx.phase = "review"
    item, = build_checks.discover(tmp_path, "test", "python")
    item["timeout"] = 25
    monkeypatch.setattr(build_checks, "discover", lambda *a, **kw: [item])
    calls = []

    def run(folder, argv, timeout):
        calls.append((argv, timeout))
        return {"exit_code": 0, "output": "", "error": "", "truncated": False}

    monkeypatch.setattr(build_checks, "_run", run)
    assert build_checks.reviewer_check(ctx, {"purpose": "test"})["status"] == "passed"
    assert "--advisory" in calls[0][0] and calls[0][1] == 25
    ctx.state["factory"]["ocr_proof"] = False
    del item["timeout"]
    assert build_checks.reviewer_check(ctx, {"purpose": "test"})["status"] == "passed"
    assert calls[1] == ([sys.executable, "-m", "pytest", "--ignore=tests/test_excluded.py"], 300)


def test_new_runner_needs_reapproval_but_reuses_matching_ocr_environment(monkeypatch, tmp_path):
    from wf_composer import check_safety

    row = dict(cwd="ocr", purpose="test", signature="dependencies", risks=[], scripts={})
    previous = dict(source=dict(row), signature="old-profile", ignored=[], runner=None)
    state = dict(phases=["verify"], factory=dict(ocr_proof=True), check_choices={"ocr":previous})
    prompts = []

    def authorize(kind, *_):
        prompts.append(kind)
        return {"action":"isolated_checks"}

    ctx = SimpleNamespace(phase="verify", state=state, config={"phases":{"verify":{"settings":{}}}},
                          commands={}, workspace=tmp_path, read=lambda _: "", ask=authorize, checkpoint=lambda:None)
    monkeypatch.setattr(check_safety, "inspect", lambda *_:[row.copy()])
    check_safety.preflight(ctx)
    assert prompts == ["check_scope"]
    choice = state["check_choices"]["ocr"]
    assert choice["signature"] != previous["signature"]
    assert choice["environment_key"] == "old-profile"
    check_safety.preflight(ctx)
    assert prompts == ["check_scope"]
    row["signature"] = "new-dependencies"
    check_safety.preflight(ctx)
    assert prompts == ["check_scope", "check_scope"]
    assert "environment_key" not in state["check_choices"]["ocr"]
