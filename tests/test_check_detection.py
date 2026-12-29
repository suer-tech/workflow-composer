"""Verify runner selection on disposable projects, including real subprocess checks."""

import json
import shutil

import pytest
from test_pipeline_quality import Context

from wf_composer.check_detection import discover
from wf_composer.phase_quality import _execute_check, execute_quality


def write(root, name, text=""):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


CASE = """import unittest
class Classic(unittest.TestCase):
    def test_classic(self):
        self.assertTrue(True)
"""


def test_mixed_suite_addition_is_rediscovered_and_failing_function_blocks_review(tmp_path):
    ctx = Context(tmp_path)
    write(tmp_path, "requirements.txt", "# installation without pytest\n")
    write(tmp_path, "tests/test_mailer.py", CASE)
    (first,) = _execute_check(ctx, "test", None)
    assert "unittest" in first["argv"] and "Ran 1 test" in first["output"]
    assert ctx.commands == []
    write(
        tmp_path,
        "tests/test_maintenance.py",
        "def test_backup(tmp_path): assert tmp_path.is_dir()\n"
        "def test_does_not_create_state(): assert False\n"
        "def test_journal(): pass\n",
    )
    write(tmp_path, "tests/test_scheduled.py", "def test_once(): pass\ndef test_retry(): pass\n")
    ctx.data.clear()
    result = execute_quality(ctx, "Verify")
    (record,) = result["checks"]
    assert record["argv"][1:] == ["-m", "pytest"]
    assert "1 failed, 5 passed" in record["output"]
    assert result["observations"] and "test_does_not_create_state" in record["output"]
    assert "pytest" in json.loads(ctx.files["verify.json"])["checks"][0]["detected"]
    assert ctx.calls == ctx.questions == []


@pytest.mark.parametrize(
    "filename,source",
    [
        ("tests/unit/test_nested.py", "def test_nested(): pass"),
        ("tests/feature_test.py", "class TestFeature:\n    def test_it(self): pass"),
        ("test_example.py", "from unittest.mock import patch\ndef test_one(): pass"),
        ("tests/test_unusual.py", "async def test_job(): pass"),
        ("tests/test_broken.py", "def test_invalid("),
        ("conftest.py", ""),
        ("pytest.ini", "[pytest]"),
        ("pyproject.toml", "[tool.pytest.ini_options]\ntestpaths=['tests']"),
        ("requirements-dev.txt", "pytest>=8"),
    ],
)
def test_pytest_wins_even_with_testcase(tmp_path, filename, source):
    write(tmp_path, "tests/test_legacy.py", CASE)
    write(tmp_path, filename, source)
    (check,) = discover(tmp_path, "test")
    assert check["argv"][:3] == ["python", "-m", "pytest"]


def test_nonstandard_unittest_names_still_collected(tmp_path):
    write(tmp_path, "tests/testLegacy.py", CASE)
    write(tmp_path, "tests/total_test.py", "def test_total(): pass")
    (check,) = _execute_check(Context(tmp_path), "test", "python")
    assert "2 passed" in check["output"]


def test_zero_unittest_cases_cannot_pass(tmp_path):
    write(tmp_path, "tests/test_empty.py", "import unittest\nclass Empty(unittest.TestCase): pass")
    (check,) = _execute_check(Context(tmp_path), "test", None)
    assert check["exit_code"] != 0
    assert "не обнаружил тестов" in check["measurement_warning"]


@pytest.mark.parametrize(
    "name,source,module",
    [
        ("pyproject.toml", "[tool.ruff.lint]\nselect=['F']", "ruff"),
        ("requirements-dev.txt", "flake8==7.0", "flake8"),
        ("setup.cfg", "[flake8]\nmax-line-length=80", "flake8"),
        ("pyproject.toml", "[tool.pylint.main]", "pylint"),
        ("requirements.txt", "somepackage", "ruff"),
    ],
)
def test_python_linters(tmp_path, name, source, module):
    write(tmp_path, name, source)
    write(tmp_path, "app.py", "x=1")
    (check,) = discover(tmp_path, "lint", "py")
    assert check["argv"][:3] == ["python", "-m", module]


def test_ruff_does_not_rewrite_code(tmp_path):
    pytest.importorskip("ruff")
    write(tmp_path, "pyproject.toml", "[tool.ruff]\nfix=true")
    write(tmp_path, "app.py", "import math\n")
    (record,) = _execute_check(Context(tmp_path), "lint", None)
    assert "F401" in record["output"] and record["exit_code"] != 0
    assert (tmp_path / "app.py").read_text() == "import math\n"


@pytest.mark.parametrize(
    "lock,manager",
    [("pnpm-lock.yaml", "pnpm"), ("bun.lockb", "bun"), ("yarn.lock", "yarn"), ("package-lock.json", "npm")],
)
def test_node_plan_uses_package_manager_and_ci_script(tmp_path, lock, manager):
    write(tmp_path, lock)
    write(
        tmp_path,
        "package.json",
        json.dumps({"scripts": {"test": "vitest --watch", "test:ci": "vitest run", "lint": "eslint ."}}),
    )
    assert discover(tmp_path, "test", "ts")[0]["argv"] == [manager, "run", "test:ci"]
    assert discover(tmp_path, "lint")[0]["argv"] == [manager, "run", "lint"]
    write(tmp_path, "package.json", '{"packageManager":"npm@11","scripts":{"lint":"eslint ."}}')
    assert discover(tmp_path, "lint")[0]["argv"][0] == "npm"


def test_invalid_or_placeholder_scripts_are_not_used(tmp_path):
    for content in ("{", '{"scripts":{"test":"echo no test specified","lint":"eslint --fix ."}}'):
        write(tmp_path, "package.json", content)
        assert not discover(tmp_path, "test")
        assert not discover(tmp_path, "lint")


def test_saved_command_overrides_only_its_language_and_ignored_folders_are_skipped(tmp_path):
    write(tmp_path, "web/package.json", '{"scripts":{"lint":"eslint ."}}')
    write(tmp_path, "backend/requirements.txt")
    for folder in (".venv", "node_modules", ".git", ".wf-composer", "dist", "vendor"):
        write(tmp_path, folder + "/package.json", '{"scripts":{"lint":"unexpected"}}')
    saved = {"purpose": "lint", "language": "py", "argv": ["custom", "arg with spaces"]}
    checks = discover(tmp_path, "lint", commands=[saved])
    assert checks[0] == saved and len(checks) == 2 and checks[1]["cwd"] == "web"
    assert discover(tmp_path, "lint", "python", [saved]) == [saved]


def test_two_subprojects_same_argv_do_not_share_results(tmp_path):
    for path in ("a", "b"):
        write(tmp_path, path + "/requirements.txt")
        write(
            tmp_path,
            path + "/tests/test_example.py",
            CASE.replace("True(True)", "True(" + str(path == "a") + ")"),
        )
    records = _execute_check(Context(tmp_path), "test", None)
    assert [(r["cwd"], r["exit_code"]) for r in records] == [("a", 0), ("b", 1)]


@pytest.mark.skipif(not shutil.which("npm"), reason="npm is not installed")
def test_node_script_in_subdirectory(tmp_path):
    write(tmp_path, "client/package.json", json.dumps({"scripts": {"test": 'node -e "console.log(12345)"'}}))
    ctx = Context(tmp_path)
    with pytest.raises(ValueError, match="declined"):
        _execute_check(ctx, "test", None)
    ctx.ask = lambda *a: {"action": "register"}
    (record,) = _execute_check(ctx, "test", None)
    assert record["exit_code"] == 0 and "12345" in record["output"]
    assert record["cwd"] == "client" and not ctx.calls
    ctx.ask = lambda *a: {"action": "reject"}
    assert _execute_check(ctx, "test", None) == [record]
    write(tmp_path, "client/package.json", json.dumps({"scripts": {"test": "node --version"}}))
    with pytest.raises(ValueError, match="declined"):
        _execute_check(ctx, "test", None)


@pytest.mark.parametrize(
    "name,expected",
    [
        ("go.mod", ["go", "test", "./..."]),
        ("Cargo.toml", ["cargo", "test", "--workspace"]),
        ("example.sln", ["dotnet", "test"]),
        ("pom.xml", ["mvn", "test"]),
        ("Makefile", ["make", "test"]),
    ],
)
def test_additional_toolchains(tmp_path, name, expected):
    write(tmp_path, name, "test:\n\tcheck\n")
    assert discover(tmp_path, "test")[0]["argv"] == expected
