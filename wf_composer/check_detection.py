"""Read-only discovery of Verify commands. Never import project code here."""

from __future__ import annotations

import ast
import hashlib
import json
import configparser
import shlex
import tomllib
from pathlib import Path

_ALIASES = {
    "py": "python",
    "js": "javascript",
    "ts": "javascript",
    "typescript": "javascript",
    "node": "javascript",
    "golang": "go",
    "rs": "rust",
    "c#": "dotnet",
    "cs": "dotnet",
}
_SKIP = {
    ".git",
    ".wf-composer",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    "vendor",
    "target",
    "coverage",
    "site-packages",
    "composer-data",
    "fixtures",
    "__fixtures__",
    "examples",
    "generated",
    "bin",
    "obj",
}
_PY = {
    "pyproject.toml",
    "requirements.txt",
    "setup.cfg",
    "setup.py",
    "pytest.ini",
    ".pytest.ini",
    "Pipfile",
    "tox.ini",
    "ruff.toml",
    ".ruff.toml",
    ".flake8",
    ".pylintrc",
    "requirements-dev.txt",
}
_LOCKS = {
    "pnpm-lock.yaml": "pnpm",
    "yarn.lock": "yarn",
    "bun.lock": "bun",
    "bun.lockb": "bun",
    "package-lock.json": "npm",
    "npm-shrinkwrap.json": "npm",
}


def canonical(language):
    name = (language or "auto").strip().casefold()
    return _ALIASES.get(name, name)


def _read(path):
    if not path.is_file() or path.is_symlink():
        return ""
    with path.open("rb") as stream:
        return stream.read(1024 * 1024).decode("utf-8-sig", "replace")


def _manifest(root, name, parse):
    try:
        data = parse(_read(root / name))
        return data if isinstance(data, dict) else {}
    except (ValueError, RecursionError):
        return {}


def _directories(root):
    for base, dirs, files in root.walk():
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and d not in _SKIP
            and not (base / d).is_junction()
            and not (base / d).is_symlink()
            and not (base / d / ".git").exists()
        )
        yield base, {f for f in files if not (base / f).is_symlink()}


def _python_files(root, tree):
    """Stop at a nested Python package with its own project manifest."""
    nested = [
        d
        for d, names in tree.items()
        if d != root
        and d.is_relative_to(root)
        and names & {"pyproject.toml", "setup.py", "requirements.txt", "pytest.ini", ".pytest.ini"}
    ]
    for folder, names in tree.items():
        if not folder.is_relative_to(root) or any(folder.is_relative_to(d) for d in nested):
            continue
        for name in sorted(names):
            if name.endswith(".py") and (
                name.startswith("test") or name.endswith("_test.py") or name == "conftest.py"
            ):
                yield folder / name


def package_name(requirement):
    """Distribution name before extras, version constraints, URL or environment markers."""
    if not isinstance(requirement, str):
        return ""
    requirement = requirement.strip()
    for i, char in enumerate(requirement):
        if not (char.isalnum() or char in "-_."):
            return requirement[:i].lower()
    return requirement.lower()


def _python_tools(root, names):
    config = _manifest(root, "pyproject.toml", tomllib.loads)
    tools = config.get("tool", {})
    tools = tools if isinstance(tools, dict) else {}
    found = set(tools)

    def dependencies(items):
        if isinstance(items, (list, dict)):
            found.update(package_name(item) for item in items)

    def groups(items):
        if isinstance(items, dict):
            for group in items.values():
                dependencies(group)

    project = config.get("project")
    if isinstance(project, dict):
        dependencies(project.get("dependencies"))
        groups(project.get("optional-dependencies"))
    groups(config.get("dependency-groups"))
    for name in ("poetry", "uv"):
        tool = tools.get(name)
        if isinstance(tool, dict):
            dependencies(tool.get("dependencies"))
            dependencies(tool.get("dev-dependencies"))
            if isinstance(tool.get("group"), dict):
                for group in tool["group"].values():
                    if isinstance(group, dict):
                        dependencies(group.get("dependencies"))
    if "Pipfile" in names:
        pipfile = _manifest(root, "Pipfile", tomllib.loads)
        for group in ("packages", "dev-packages"):
            dependencies(pipfile.get(group))
    for name in names:
        if name.startswith("requirements") and name.endswith((".txt", ".in")):
            dependencies(_read(root / name).splitlines())
        elif name in {"setup.cfg", "tox.ini"}:
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                parser.read_string(_read(root / name))
            except configparser.Error:
                continue
            for section in parser.sections():
                found.add(section.lower().removeprefix("tool:"))
                for key, value in parser.items(section):
                    if key in {"deps", "install_requires", "tests_require"} or section == "options.extras_require":
                        dependencies(value.splitlines())
    return found & {"pytest", "ruff", "flake8", "pylint"}


def _runner(root, tests, configured):
    """unittest discovery silently ignores standalone functions and non-package subdirectories."""
    if configured:
        return "pytest"
    cases = False
    for path in tests:
        rel = path.relative_to(root)
        if path.name == "conftest.py":
            return "pytest"
        try:
            nodes = ast.parse(_read(path)).body
        except (SyntaxError, RecursionError):
            return "pytest"
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                return "pytest"
            if isinstance(node, ast.ClassDef):
                if any(
                    getattr(b, "id", getattr(b, "attr", "")) in {"TestCase", "IsolatedAsyncioTestCase"}
                    for b in node.bases
                ):
                    if rel.parent != Path("tests") or not path.name.startswith("test"):
                        return "pytest"
                    cases = True
                elif node.name.startswith("Test"):
                    return "pytest"
    return "unittest" if cases else None


def _python(root, names, tests, purpose):
    tools = _python_tools(root, names)
    if purpose == "test":
        configured = "pytest" in tools or bool(names & {"pytest.ini", ".pytest.ini"})
        runner = _runner(root, tests, configured)
        if runner == "unittest":
            return ["python", "-m", "unittest", "discover", "-s", "tests"], "Классы unittest.TestCase"
        if runner:
            argv = ["python", "-m", "pytest"]
            # Keep unittest's broader test*.py convention when switching to pytest.
            if any(
                not (p.name.startswith("test_") or p.name.endswith("_test.py") or p.name == "conftest.py")
                for p in tests
            ) and not any(
                "python_files" in _read(root / f)
                for f in ("pytest.ini", ".pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini")
            ):
                argv += ["-o", "python_files=test*.py *_test.py"]
            return argv, "Настройки pytest" if configured else "Структура тестов Python · pytest"
    else:
        if names & {"ruff.toml", ".ruff.toml"} or "ruff" in tools:
            return ["python", "-m", "ruff", "check", "--no-fix", "."], "Настройки Ruff"
        if ".flake8" in names or "flake8" in tools:
            return ["python", "-m", "flake8", "."], "Настройки Flake8"
        if names & {".pylintrc", "pylintrc"} or "pylint" in tools:
            return ["python", "-m", "pylint", "--recursive=y", "."], "Настройки Pylint"
        return ["python", "-m", "ruff", "check", "--no-fix", "."], "Для Python по умолчанию выбран Ruff"
    return None


def _manager(root, folder, tree, package):
    while True:
        specified = package.get("packageManager")
        if isinstance(specified, str):
            name = specified.split("@", 1)[0]
            return name if name in _LOCKS.values() else None
        found = {_LOCKS[f] for f in tree[folder] & _LOCKS.keys()}
        if found:
            return found.pop() if len(found) == 1 else None
        if folder == root:
            return "npm"
        folder = folder.parent
        package = _manifest(folder, "package.json", json.loads)


def _node(root, folder, tree, purpose):
    package = _manifest(folder, "package.json", json.loads)
    scripts = package.get("scripts")
    scripts = scripts if isinstance(scripts, dict) else {}
    manager = _manager(root, folder, tree, package)
    if not manager:
        return None
    for name in (purpose + ":ci", purpose):
        script = scripts.get(name)
        if not isinstance(script, str) or not script.strip():
            continue
        # Inspect commands, not the language of placeholder messages printed by npm init.
        lexer = shlex.shlex(script, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        try:
            words = [word.casefold() for word in lexer]
        except ValueError:
            continue
        if not words or words[0] in {"echo", "printf", "exit", "true", "false", ":"}:
            continue
        # Include arguments inside quoted shell commands as well as direct executable flags.
        if any(arg == "watch" or arg.startswith(("--watch", "--fix", "--write"))
               for word in words for arg in word.split()):
            continue
        return [manager, "run", name], "package.json · " + name
    deps = set()
    for section in ("dependencies", "devDependencies"):
        if isinstance(package.get(section), dict):
            deps.update(package[section])
    names = tree[folder]
    if any(n.startswith(("eslint.config.", ".eslintrc")) for n in names):
        deps.add("eslint")
    if names & {"biome.json", "biome.jsonc"}:
        deps.add("@biomejs/biome")
    for runner in ("vitest", "jest"):
        if any(n.startswith(runner + ".config.") for n in names):
            deps.add(runner)
    if purpose == "test":
        choices = [("vitest", ["vitest", "run"]), ("jest", ["jest", "--ci"]), ("mocha", ["mocha"])]
    else:
        choices = [("eslint", ["eslint", "."]), ("@biomejs/biome", ["biome", "lint", "."])]
    found = [args for dep, args in choices if dep in deps]
    if len(found) != 1:
        return None
    # Use the package manager's local binary resolution, never npx with implicit downloads.
    prefix = {
        "npm": ["npm", "exec", "--offline", "--yes=false", "--"],
        "bun": ["bun", "run"],
        "pnpm": ["pnpm", "exec"],
        "yarn": ["yarn", "exec"],
    }[manager]
    return prefix + found[0], "package.json · " + found[0][0]


def _native(names, purpose):
    test = purpose == "test"
    if "go.mod" in names:
        yield (
            "go",
            (
                ["go", "test", "./..."]
                if test
                else ["golangci-lint", "run"]
                if any(f.startswith(".golangci.") for f in names)
                else ["go", "vet", "./..."]
            ),
            "go.mod",
        )
    if "Cargo.toml" in names:
        yield (
            "rust",
            (
                ["cargo", "test", "--workspace"]
                if test
                else ["cargo", "clippy", "--workspace", "--all-targets", "--", "-D", "warnings"]
            ),
            "Cargo.toml",
        )
    if any(f.endswith((".sln", ".slnx", ".csproj", ".fsproj")) for f in names):
        yield "dotnet", (["dotnet", "test"] if test else ["dotnet", "format", "--verify-no-changes"]), ".NET"
    if "pom.xml" in names and test:
        yield "java", ["mvn", "test"], "pom.xml"
    elif names & {"build.gradle", "build.gradle.kts"} and test:
        yield "java", ["gradle", "test"], "Gradle"


def discover(workspace, purpose, language=None, commands=(), *, directory=None, preferences=None):
    """Return a read-only plan. A saved command takes precedence within its language."""
    root = Path(workspace).resolve(strict=True)
    selected=(preferences or {}).get(purpose+"_command")
    if selected and purpose in ("test","lint"):
        import json
        folder=root/(directory or ".")
        if not folder.is_relative_to(root) or folder.resolve()!=folder or not folder.is_dir():
            raise ValueError("Недоступен каталог проверки")
        for cmd in commands:
            if cmd["purpose"]==purpose and [cmd["language"],cmd["argv"]]==json.loads(selected):
                return [dict(cmd,cwd=directory or ".",detected="Выбрана команда проекта")]
        raise ValueError("Выбранная команда "+purpose+" изменилась. Выберите команду в Verify.")
    if directory and directory != "." and purpose in ("test", "lint"):
        folder = root / directory
        if not folder.is_relative_to(root) or folder.resolve() != folder or not folder.is_dir():
            raise ValueError("Недоступен каталог проверок внутри проекта")
        # A registered root command must never silently run in a different directory.
        checks = discover(folder, purpose, language)
        if not checks:
            raise ValueError("Не найдена команда " + purpose + " в " + directory)
        return [dict(row, cwd=(folder / row["cwd"]).relative_to(root).as_posix()) for row in checks]
    target = canonical(language)
    selected = [
        c
        for c in commands
        if c["purpose"].casefold() == purpose and target in ("auto", canonical(c["language"]))
    ]
    if purpose not in ("test", "lint") or (selected and target != "auto"):
        return selected
    fixed = {canonical(c["language"]) for c in selected}
    if "auto" in fixed:
        return selected
    tree = dict(_directories(root))
    owners = {}

    def wanted(folder, lang):
        if lang in fixed or target not in ("auto", lang):
            return False
        return not any(parent in owners.get(lang, ()) for parent in folder.parents)

    def add(folder, lang, match):
        if match:
            argv, reason = match
            row = {
                "language": lang,
                "purpose": purpose,
                "argv": argv,
                "cwd": folder.relative_to(root).as_posix(),
                "detected": reason,
            }
            # Unlike a fixed runner, a named script can contain arbitrary shell commands.
            # Bind permission to this revision, without sending the script text to the UI.
            if argv[0] == "make" or (argv[0] in _LOCKS.values() and argv[1] == "run" and len(argv) == 3):
                manifest = reason if argv[0] == "make" else "package.json"
                row["script_revision"] = hashlib.sha256(_read(folder / manifest).encode()).hexdigest()
            selected.append(row)
            owners.setdefault(lang, set()).add(folder)

    for folder, names in tree.items():
        has_python = bool(names & _PY) or any(n.endswith(".py") for n in names)
        has_tests = folder / "test" in tree or folder / "tests" in tree
        if wanted(folder, "python") and (names & _PY or has_tests or folder == root):
            tests = list(_python_files(folder, tree))
            if has_python or tests:
                add(folder, "python", _python(folder, names, tests, purpose))
        if "package.json" in names and wanted(folder, "javascript"):
            add(folder, "javascript", _node(root, folder, tree, purpose))
        for lang, argv, evidence in _native(names, purpose):
            if wanted(folder, lang):
                add(folder, lang, (argv, evidence))
        if folder == root and not selected and names & {"Makefile", "makefile"}:
            makefile = "Makefile" if "Makefile" in names else "makefile"
            targets = (line.partition(":") for line in _read(root / makefile).splitlines()
                       if not line.startswith("\t"))
            if any(colon and "#" not in left and purpose in left.split()
                   and not right.startswith("=") for left, colon, right in targets):
                add(folder, target, (["make", purpose], makefile))
                break
    return selected
