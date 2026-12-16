from types import SimpleNamespace

import pytest

from wf_composer import phase_quality, verify_scope
from wf_composer.phase_quality import _execute_check


@pytest.fixture
def sample(tmp_path, monkeypatch):
    for name in ("app", "sibling"):
        package = tmp_path / name
        (package / "tests").mkdir(parents=True)
        (package / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths=["tests"]')
        (package / "tests/test_file.py").write_text("def test_ok(): pass")
    (tmp_path / "runner.py").write_text("parser.add_argument('selectors', nargs='*')")
    choice = dict(runner="runner.py", ignored=[])
    ctx = SimpleNamespace(phase="verify", item={"active_check": "test"}, data={}, workspace=tmp_path,
                          commands=[], config={"phases": {"verify": {"settings": dict(
                              language="auto", checks=["test", "lint", "coverage"])}}},
                          state={"snapshot": {"tree": "v1"}, "check_choices": {"app": choice}})
    changes = ["app/tests/test_file.py", "docs/note.md"]
    monkeypatch.setattr(verify_scope, "_changed", lambda root: changes)
    return ctx, dict(tree="v1", project="app", files=["tests/test_file.py"]), changes


def test_scope_only_applies_to_one_verify_attempt(sample, monkeypatch):
    ctx, request, _ = sample
    ctx.item["verify_scope"] = verify_scope.select(ctx, request)
    monkeypatch.setattr(phase_quality, "isolated_test", lambda *_: (["python", str(ctx.workspace/"runner.py")], {}))
    monkeypatch.setattr(phase_quality, "_python_tool", lambda *_: "python")
    monkeypatch.setattr(phase_quality, "_run", lambda cwd, argv, timeout: dict(
        argv=argv, output='{"coverage":{"code":80}}' if "coverage" in argv else "", exit_code=0))
    test, = _execute_check(ctx, "test", None)
    lint, = _execute_check(ctx, "lint", None)
    assert test["scope"]["excluded_projects"] == ["sibling"]
    assert test["cwd"] == "app" and test["argv"][-1] == "tests/test_file.py"
    assert lint["argv"][-4:] == ["--config", "app/pyproject.toml", "--", "app/tests/test_file.py"]
    ctx.commands.append(dict(language="python", purpose="coverage", argv=["coverage", "json"]))
    coverage, = _execute_check(ctx, "coverage", None)
    assert "scope" not in coverage
    ctx.state["snapshot"]["tree"] = "v2"
    with pytest.raises(ValueError, match="snapshot"):
        _execute_check(ctx, "test", None)
    ctx.item = {}
    assert len(_execute_check(ctx, "test", None)) == 2


@pytest.mark.parametrize("extra", ["app/tests/test_missing.py", "sibling/code.py", "shared.py", "app/src/a.py"])
def test_scope_never_hides_changed_code_or_another_test(sample, extra):
    ctx, request, changes = sample
    changes.append(extra)
    with pytest.raises(ValueError):
        verify_scope.select(ctx, request)


def test_scope_rejects_flags_or_stale_snapshot(sample):
    ctx, request, _ = sample
    for change in ({"tree": "stale"}, {"files": ["--collect-only"]}, {"project": "../app"}):
        with pytest.raises(ValueError):
            verify_scope.select(ctx, {**request, **change})


def test_exact_local_script_is_bound_to_attempt_and_snapshot(sample, monkeypatch, tmp_path):
    import hashlib
    import os
    from wf_composer import check_safety

    ctx, request, _ = sample
    ctx.item["verify_scope"] = verify_scope.select(ctx, request)
    ctx.state["check_choices"]["app"]["signature"] = "s"
    ctx.run_id = tmp_path.name
    ctx.engine = SimpleNamespace(store=SimpleNamespace(db_path=tmp_path.parent/"db"),
                                 before_operation=lambda _: None)
    python = tmp_path / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python.parent.mkdir()
    python.touch()
    monkeypatch.setattr(check_safety, "_check_env", lambda *_: tmp_path)
    folder = tmp_path.parent/"checks"/ctx.run_id/"v1"
    folder.mkdir(parents=True, exist_ok=True)
    file = folder/"coverage.py"
    file.write_text("print('ok')")
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    ctx.item["local_checks"] = {"coverage": digest}
    monkeypatch.setattr(phase_quality, "_run", lambda *args: dict(output="ok", error="", exit_code=0))
    with pytest.raises(ValueError, match="machine-readable"):
        _execute_check(ctx, "coverage", None)
    argv = verify_scope.local_check(ctx, "coverage", digest)["argv"]
    assert argv[1:4] == ["-I", "-X", "utf8"]
    broken = '{"coverage":{"code":82}}\nTraceback (most recent call last):\nUnicodeEncodeError'
    monkeypatch.setattr(phase_quality, "_run", lambda *args: dict(output=broken, error="", exit_code=1))
    with pytest.raises(ValueError, match="UnicodeEncodeError"):
        _execute_check(ctx, "coverage", None)
    assert not ctx.data["quality_checks"]
    monkeypatch.setattr(phase_quality, "_run", lambda *args: dict(output='{"coverage":{"code":82}}',exit_code=0))
    result, = _execute_check(ctx, "coverage", None)
    assert result["sha256"] == digest and result["tree"] == "v1"
    assert not ctx.commands
    file.write_text("print('changed')")
    with pytest.raises(ValueError, match="measurement"):
        _execute_check(ctx, "coverage", None)
    with pytest.raises(ValueError):
        verify_scope.local_check(ctx, "../../outside", digest)


def test_measurement_recovery_preserves_real_verify_failures(sample, monkeypatch):
    ctx, request, _ = sample
    scope = verify_scope.select(ctx, request)
    previous = dict(phase="verify", story_id="S00", snapshot=ctx.state["snapshot"])
    ctx.item = dict(phase="build", story_id="S00", return_from="verify")
    ctx.phase, ctx.sid = "build", "S00"
    ctx.state.update(queue=[ctx.item, dict(phase="verify", story_id="S00"), dict(phase="review")],
                     results=[previous], counts={"S00": 0})
    test = dict(purpose="test", argv=["pytest"], exit_code=1, scope=scope)
    mutation = dict(purpose="mutation", exit_code=1, sha256="before", output="failed to run")
    previous["result"] = dict(defect=True, checks=[test, mutation])
    monkeypatch.setattr(verify_scope, "local_check", lambda *_: None)
    with pytest.raises(ValueError):
        verify_scope.retry_measurement(ctx, {"mutation": "after"})
    test["exit_code"] = 0
    mutation["output"] = '{"metrics":{"survived":1}}'
    with pytest.raises(ValueError):
        verify_scope.retry_measurement(ctx, {"mutation": "after"})
    mutation["output"] = "invalid tool"
    verify_scope.retry_measurement(ctx, {"mutation": "after"})
    current = ctx.state["queue"][0]
    assert current["phase"] == "verify" and ctx.state["counts"]["S00"] == 1
    assert list(current["data"]["quality_checks"].values()) == [test]
    assert current["local_checks"] == {"mutation": "after"}
    assert previous["result"]["defect"]


def test_pin_scope_before_verify_does_not_change_other_stories(sample):
    ctx, request, _ = sample
    ctx.item = {}
    verify_scope.prepare_verification(ctx, {"verify_scope": request})
    assert ctx.item["verify_scope"]["excluded_projects"] == ["sibling"]
    assert "verify_scope" not in ctx.state
    ctx.item["entered"] = True
    with pytest.raises(ValueError):
        verify_scope.prepare_verification(ctx, {"verify_scope": request})


def test_retry_after_output_error_requires_same_tree(sample,monkeypatch):
    from wf_composer import git_ops
    ctx, request, _ = sample
    scope = verify_scope.select(ctx, request)
    ctx.phase,ctx.sid,ctx.run_id,ctx.task,ctx.engine = "build","S00","r",{"id":"task"},SimpleNamespace(store=None)
    ctx.item = dict(phase="build", story_id="S00", return_from="verify", entered=True,
                    revision_paths={"implementation.md":"prior"})
    old = {"tree":"v1"}
    partial = '{"totals":{"covered_lines":1,"num_statements":2}}\nTraceback (most recent call last):\nUnicodeEncodeError: encoding'
    checks = [dict(purpose="test", argv=["pytest"], exit_code=0, scope=scope),
              dict(purpose="coverage", exit_code=1, sha256="before", output=partial)]
    previous=dict(phase="verify",story_id=ctx.sid,snapshot=old,result=dict(defect=True,checks=checks))
    ctx.state.update(queue=[ctx.item,dict(phase="verify",story_id="S00")],counts={"S00":1},
                     artifacts={"S00":{"implementation.md":"changed"}},results=[previous])
    monkeypatch.setattr(verify_scope,"local_check",lambda *_:None)
    monkeypatch.setattr(git_ops,"check_run_workspace",lambda *a,**kw:{"tree":"new"})
    with pytest.raises(ValueError,match="snapshot"):
        verify_scope.retry_measurement(ctx,{"coverage":"fixed"})
    monkeypatch.setattr(git_ops,"check_run_workspace",lambda *a,**kw:old)
    verify_scope.retry_measurement(ctx,{"coverage":"fixed"})
    assert ctx.state["artifacts"]["S00"]["implementation.md"]=="prior"
    assert ctx.state["queue"][0]["phase"]=="verify"
