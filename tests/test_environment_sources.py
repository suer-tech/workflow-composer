"""Discover project evidence without running project scripts or exposing their contents."""
import json

from wf_composer.environment_sources import inventory


def _write(root, files):
    for source, text in files.items():
        path = root / source
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text, encoding="utf-8")


def test_nested_project_and_ci_ocr_profile(tmp_path):
    _write(tmp_path, {
        "OCR-document-parser/pyproject.toml": """
[project]
dependencies = ["pydantic>=2"]
[project.optional-dependencies]
dev = ["pytest>=8.2.0", "pytest-asyncio>=0.23.0", "ruff>=0.5.0"]
[dependency-groups]
qa = ["coverage"]
test = [{include-group = "qa"}, "pytest"]
""",
        "OCR-document-parser/admin_ops/Dockerfile": """
FROM python:3.12
RUN pip install --no-cache-dir \\
    'openai-codex==0.154.0' \\
    'mcp==1.30.0'
""",
        ".github/workflows/ocr-ops-ci.yml": """
on: push
jobs:
  validate:
    steps:
    - name: Install
      working-directory: .
      run: python -m pip install -e 'OCR-document-parser[dev]' openai-codex==0.154.0 mcp==1.30.0
""",
    })
    rows = inventory(tmp_path, {"language": "py", "cwd": "OCR-document-parser"})
    assert rows[0]["source"] == "OCR-document-parser/pyproject.toml"
    assert rows[0]["profiles"] == {
        "main": ["pydantic>=2"], "extra:dev": ["pytest-asyncio>=0.23.0", "pytest>=8.2.0", "ruff>=0.5.0"],
        "group:qa": ["coverage"], "group:test": ["coverage", "pytest"],
    }
    ci, docker = rows[1:]
    assert ci["profiles"]["ci:validate"] == docker["profiles"]["docker"] == ["mcp==1.30.0", "openai-codex==0.154.0"]
    assert ci["steps"] == [{"job": "validate", "cwd": ".", "references": ["OCR-document-parser[dev]"]}]


def test_multilanguage_inventory_does_not_expose_files_or_run_scripts(tmp_path):
    _write(tmp_path, {
        "web/package.json": json.dumps({"devDependencies": {"@scope/tool": "private-value"},
                                        "scripts": {"test:unit": "echo private-value"}}),
        "web/package-lock.json": "private-value",
        "web/yarn.lock": "private-value",
        "web/node_modules/example/package.json": "{}",
        "rust/Cargo.toml": '[dev-dependencies]\nproptest = "1.0"',
        "backend/go.mod": "private-value",
        "java/pom.xml": "private-value",
        "java/build.gradle.kts": "private-value",
        "dotnet/Service.csproj": "private-value",
        "AGENTS.md": "private-value",
        "Makefile": "private-value",
        "service/setup.py": 'raise RuntimeError("private-value")',
        "service/requirements.txt": "requests>=2\ncustom @ https://private-value.invalid/pkg",
        ".github/workflows/check.yml": """
jobs:
  tests:
    env: {MY_KEY: private-value}
    steps:
    - run: |
        echo private-value
        pip install -r service/requirements.txt
""",
        ".env": "private-value",
        ".venv/requirements.txt": "ignored",
        ".wf-composer/requirements.txt": "ignored",
        "nested/.git/config": "private-value",
        "nested/requirements.txt": "ignored",
    })
    rows = inventory(tmp_path)
    assert "private-value" not in json.dumps(rows)
    data = {row["source"]: row for row in rows}
    assert {row["language"] for row in rows} == {"shared", "python", "javascript", "go", "rust", "java", "dotnet"}
    assert set(data) == {"web/package.json", "web/package-lock.json", "web/yarn.lock", "rust/Cargo.toml",
                         "backend/go.mod", "java/pom.xml", "java/build.gradle.kts", "dotnet/Service.csproj",
                         "AGENTS.md", "Makefile", "service/setup.py", "service/requirements.txt",
                         ".github/workflows/check.yml"}
    assert data["web/package.json"]["scripts"] == ["test:unit"]
    assert data["web/package.json"]["profiles"] == {"devDependencies": ["@scope/tool"]}
    assert data["rust/Cargo.toml"]["profiles"] == {"dev-dependencies": ["proptest"]}
    assert data["service/requirements.txt"]["profiles"] == {"requirements": ["requests>=2"]}
    assert data[".github/workflows/check.yml"]["steps"] == [{"job": "tests", "references": ["service/requirements.txt"]}]


def test_invalid_manifests_and_links_do_not_break_inventory(tmp_path):
    outside = tmp_path / "outside"
    outside.write_text("demo-lib")
    root = tmp_path / "project"
    _write(root, {"package.json": "{", "pyproject.toml": "broken", "README.md": "ok",
                  ".github/workflows/ci.yml": "!!python/object/apply:os.system ['echo invalid']",
                  "requirements.txt": "--index-url https://example.invalid\nproject"})
    (root / "requirements-dev.txt").hardlink_to(outside)
    rows = inventory(root)
    assert len(rows) == 5
    assert {row["source"] for row in rows if row.get("unreadable")} == {
        "package.json", "pyproject.toml", ".github/workflows/ci.yml", "requirements.txt",
    }


def test_fingerprint_responds_to_lock_and_declaration_changes_but_not_instruction_edits(tmp_path):
    _write(tmp_path, {"README.md": "intro", "requirements.txt": "demo", "package-lock.json": "{}"})
    before = inventory(tmp_path)
    _write(tmp_path, {"README.md": "edited"})
    assert inventory(tmp_path) == before
    _write(tmp_path, {"package-lock.json": '{"lockfileVersion":3}'})
    after_lock = inventory(tmp_path)
    assert after_lock != before
    _write(tmp_path, {"requirements.txt": "demo==2"})
    assert inventory(tmp_path) != after_lock
