"""Protocol- and syntax-level checks that do not depend on diagnostic prose."""
import json

import pytest

from test_pipeline_quality import Context
from wf_composer.check_detection import discover
from wf_composer.check_safety import redact, validate_args
from wf_composer.phase_quality import _test_graph, _test_signature, execute_quality
from wf_composer.static_javascript import scan_file
from wf_composer.test_recovery import _test_selectors


@pytest.mark.parametrize("output,code", [
    ("ModuleNotFoundError: printed by an intentional negative test", 1),
    ("ERROR collecting in a fixture's sample message", 1),
    ("Ran 0 tests in 0s", 0),
    ("переведённое сообщение без стандартных слов", 2),
])
def test_measurements_do_not_infer_routes_from_exit_status_or_words(tmp_path, output, code):
    ctx = Context(tmp_path)
    ctx.register("test", f"print({output!r});raise SystemExit({code})")
    verified = execute_quality(ctx, "Verify")
    assert verified["checks"][0]["exit_code"] == code
    assert output in verified["checks"][0]["output"]
    assert bool(verified["observations"]) == (code != 0)
    assert "decision" not in verified and "defect" not in verified


@pytest.mark.parametrize("private", [
    "OPENAI_API_KEY=sample-value", "refresh_token: sample-value", "Basic sample-value",
    "postgres://admin:sample-value@example.invalid/db", "https://admin:sample-value@example.invalid/path",
    "-----BEGIN RSA PRIVATE KEY-----\nsample-value\n-----END RSA PRIVATE KEY-----",
    "PASSWORD=-----BEGIN PRIVATE KEY-----\nsample-value\n-----END PRIVATE KEY-----",
    "Bearer -----BEGIN PRIVATE KEY-----\nsample-value\n-----END PRIVATE KEY-----",
    "sk-sample-value12345", "gho_sample_value12345", "eyJsample.value.sample-value",
])
def test_redaction_and_argument_rejection_are_consistent(private):
    assert "sample" not in redact(private)
    with pytest.raises(ValueError):
        validate_args(["checker", private])
    validate_args(["checker", "https://example.invalid/path"])


@pytest.mark.parametrize("script", [
    'echo "Тесты пока не подключены" && exit 1', 'vitest "--watch=true"',
    "eslint . --fix", "biome format --write ./src", "jest --watchAll", 'sh -c "eslint --fix ."',
])
def test_discovery_ignores_shell_placeholders_and_interactive_or_writing_modes(tmp_path, script):
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"test": script}}))
    assert discover(tmp_path, "test") == []


def test_discovery_uses_package_sections(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndescription="flake8"\n[tool.poetry.group.dev.dependencies]\npylint="*"\n')
    assert discover(tmp_path, "lint")[0]["argv"][2] == "pylint"


def test_graph_and_recovery_use_fences_and_selectors_without_matching_prose():
    graph = "graph LR;A[parent] -- label --> B[tests/sub/test_x.py::test_case]"
    assert _test_graph("~~~mermaid\n" + graph + "\n~~~") == graph
    assert list(_test_selectors(graph)) == [("tests/sub/test_x.py", "test_case")]


def test_js_lexer_preserves_line_numbers_and_ignores_quoted_examples(tmp_path):
    path = tmp_path / "test.js"
    path.write_text('/* eval(\n */ "\\\"eval("; // eval(\neval /* test( */ (value)')
    assert list(scan_file(path, tmp_path)) == [{"line": 3, "path": path.name, "rule": "dynamic-eval"}]
    assert _test_signature(path, path.relative_to(tmp_path)) is None
