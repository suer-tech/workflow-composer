"""Read dependency profiles and instructions as data. Never load a project's code or environment."""
import configparser
import hashlib
import json
import shlex
import tomllib
from pathlib import Path

import yaml
from packaging.requirements import InvalidRequirement, Requirement

from .check_detection import _directories, canonical
from .redaction import sensitive

_INSTRUCTIONS = {"agents.md", "agents.override.md", "readme.md", "readme.rst", "contributing.md",
                 "development.md", "testing.md", "makefile", "justfile", "taskfile.yml"}
_TYPES = {
    "python": {"pyproject.toml", "pipfile", "setup.cfg", "setup.py", "tox.ini", "noxfile.py",
               "pytest.ini", ".pytest.ini", "ruff.toml", ".ruff.toml", ".python-version"},
    "javascript": {"package.json", ".nvmrc", ".node-version"},
    "go": {"go.mod", "go.work"},
    "rust": {"cargo.toml", "rust-toolchain.toml"},
    "java": {"pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"},
    "dotnet": {"directory.packages.props", "global.json"},
}
_LOCKS = {
    "python": {"poetry.lock", "uv.lock", "pdm.lock", "pipfile.lock", "pylock.toml"},
    "javascript": {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock",
                   "bun.lock", "bun.lockb"},
    "rust": {"cargo.lock"}, "go": {"go.sum"}, "dotnet": {"packages.lock.json"},
}


def _kind(path):
    name = path.name.lower()
    if name in _INSTRUCTIONS:
        return "shared", "instructions"
    if name == "dockerfile" or name.startswith("dockerfile.") or name.endswith(".dockerfile"):
        return "shared", "docker"
    if ((path.parent.parts == (".github", "workflows") and path.suffix in (".yml", ".yaml"))
            or (len(path.parts) == 1 and name in (".gitlab-ci.yml", ".gitlab-ci.yaml",
                                                 "azure-pipelines.yml", "azure-pipelines.yaml"))):
        return "shared", "ci"
    if ((name.startswith("requirements") or path.parent.name.lower() == "requirements")
            and path.suffix in (".txt", ".in")):
        return "python", "requirements"
    if path.suffix.lower() in (".sln", ".slnx", ".csproj", ".fsproj"):
        return "dotnet", "manifest"
    for language, names in _TYPES.items():
        if name in names:
            return language, "manifest"
    for language, names in _LOCKS.items():
        if name in names:
            return language, "lock"
    return None


def _label(value, extra=""):
    return (isinstance(value, str) and value and not sensitive(value)
            and all(c.isalnum() or c in "-_." + extra for c in value))


def literal_requirement(text):
    """Only unambiguous single index distributions, without URLs, options or environment markers."""
    if (not text or not text.isascii() or any(not (c.isalnum() or c in "[]-_.+~,!=<>* ") for c in text)
            or text.lower().endswith((".whl", ".zip", ".tar.gz")) or sensitive(text)):
        return False
    try:
        spec = Requirement(text)
    except InvalidRequirement:
        return False
    return not spec.url and not spec.marker


def _pip(line, *, allow_refs=False):
    # Commands are evidence only. In CI an editable project can appear next
    # to an explicit dependency. Never pass the project or pip flags to pip.
    if any(c in line for c in "$;&|" + chr(96)):
        return [], []
    try:
        args = shlex.split(line, comments=True)
    except ValueError:
        return [], []
    if args[:2] in (["python", "-m"], ["python3", "-m"]):
        args = args[2:]
    if args[:2] == ["uv", "pip"]:
        args = args[1:]
    if args[:2] not in (["pip", "install"], ["pip3", "install"]):
        return [], []
    requirements, references = [], []
    tokens = iter(args[2:])
    for token in tokens:
        if token in ("--no-cache-dir", "--upgrade", "-U", "-q"):
            continue
        if allow_refs and token in ("-e", "--editable", "-r", "--requirement"):
            ref = next(tokens, "")
            if (not _label(ref, "/[],") or ref.startswith(("/", "-")) or ".." in ref.split("/")):
                return [], []
            references.append(ref)
        elif literal_requirement(token):
            requirements.append(token)
        else:
            return [], []
    return requirements, references


class _WorkflowLoader(yaml.SafeLoader):
    # Refuse aliases and duplicate keys instead of interpreting a different
    # command from the one visible at a given step.
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError("Unsupported workflow alias")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        data = super().construct_mapping(node, deep)
        if len(data) != len(node.value):
            raise ValueError("Duplicate workflow key")
        return data


def _ci_steps(path, text):
    try:
        workflow = yaml.load(text, Loader=_WorkflowLoader)
    except (yaml.YAMLError, ValueError, RecursionError, OverflowError) as exc:
        raise ValueError("Не удалось прочитать структуру CI.") from exc
    if not isinstance(workflow, dict):
        return
    if path.name.startswith(".gitlab-ci."):
        for job, spec in workflow.items():
            if _label(job) and isinstance(spec, dict):
                for key in ("before_script", "script"):
                    commands = spec.get(key, [])
                    for command in commands if isinstance(commands, list) else [commands]:
                        yield job, command, None
        return
    jobs = workflow.get("jobs", {})
    azure = path.name.startswith("azure-pipelines.")
    if azure:
        jobs = {"pipeline": workflow}
    if not isinstance(jobs, dict):
        return
    for job, spec in jobs.items():
        if not _label(job) or not isinstance(spec, dict) or not isinstance(spec.get("steps"), list):
            continue
        for step in spec["steps"]:
            if not isinstance(step, dict) or "uses" in step:
                continue
            yield job, step.get("script" if azure else "run"), step.get("working-directory")


def _package_table(values):
    """A plain version or wildcard in Pipfile/Poetry is not a PEP 508 requirement itself."""
    for package, version in values.items():
        if not _label(package) or package == "python" or not isinstance(version, str):
            continue
        if version and version[0].isdigit():
            version = "==" + version
        if version == "*":
            yield package
        elif version.startswith(("==", ">=", "<=", "!=", "~=", "<", ">")):
            yield package + version


def _table(values):
    return values if isinstance(values, dict) else {}


def _expanded(groups, name):
    """Include nested PEP 735 groups once, without recurring on cyclic references."""
    seen, pending = set(), [name]
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        seen.add(key)
        items = groups.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, str):
                yield item
            elif isinstance(item, dict) and isinstance(item.get("include-group"), str):
                pending.append(item["include-group"])


def _python_groups(path, text):
    name = path.name.lower()
    if name in ("setup.cfg", "tox.ini"):
        cfg = configparser.ConfigParser(interpolation=None)
        try:
            cfg.read_string(text)
        except configparser.Error as exc:
            raise ValueError("Не удалось прочитать декларацию зависимостей.") from exc
        if name == "setup.cfg":
            yield "main", cfg.get("options", "install_requires", fallback="").splitlines()
            if "options.extras_require" in cfg:
                for key, value in cfg["options.extras_require"].items():
                    yield "extra:" + key, value.splitlines()
        else:
            for section in cfg.sections():
                if section == "testenv" or section.startswith("testenv:"):
                    yield section, cfg.get(section, "deps", fallback="").splitlines()
        return
    config = tomllib.loads(text)
    if name == "pipfile":
        for key in ("packages", "dev-packages"):
            yield key, list(_package_table(_table(config.get(key))))
        return
    project = _table(config.get("project"))
    yield "main", project.get("dependencies")
    for key, deps in _table(project.get("optional-dependencies")).items():
        yield "extra:" + key, deps
    groups = _table(config.get("dependency-groups"))
    for key in groups:
        yield "group:" + key, list(_expanded(groups, key))
    tools = _table(config.get("tool"))
    yield "uv:dev", _table(tools.get("uv")).get("dev-dependencies")
    for key, deps in _table(_table(tools.get("pdm")).get("dev-dependencies")).items():
        yield "pdm:" + key, deps
    poetry = _table(tools.get("poetry"))
    for key in ("dependencies", "dev-dependencies"):
        yield "poetry:" + key, list(_package_table(_table(poetry.get(key))))
    for key, group in _table(poetry.get("group")).items():
        yield "poetry:" + key, list(_package_table(_table(_table(group).get("dependencies"))))


def python_profiles(path, text):
    """Use the same parser for inspection and the separately baseline-checked installer."""
    groups, steps = {}, []
    kind = (_kind(path) or (None, None))[1]
    if kind == "ci":
        for job, command, cwd in _ci_steps(path, text):
            if not isinstance(command, str) or "<<" in command:
                continue
            for line in command.replace("\\\n", " ").splitlines():
                requirements, refs = _pip(line, allow_refs=True)
                if not requirements and not refs:
                    continue
                groups.setdefault("ci:" + job, []).extend(requirements)
                step = {"job": job, "references": refs}
                if _label(cwd, "/") and not cwd.startswith("/") and ".." not in cwd.split("/"):
                    step["cwd"] = cwd
                steps.append(step)
    elif kind == "docker":
        for line in text.replace("\\\n", " ").splitlines():
            if line.lstrip().upper().startswith("RUN "):
                requirements, _ = _pip(line.lstrip()[4:])
                groups.setdefault("docker", []).extend(requirements)
    elif kind == "requirements":
        lines = [line.partition("#")[0].strip() for line in text.splitlines()]
        if any(line.startswith("-") for line in lines):
            raise ValueError("Файл содержит параметры установки. Нужна проверка человеком.")
        groups["requirements"] = lines
    elif path.name.lower() in ("pyproject.toml", "pipfile", "setup.cfg", "tox.ini"):
        for key, deps in _python_groups(path, text):
            if _label(key, ":") and isinstance(deps, list):
                groups.setdefault(key, []).extend(dep.strip() for dep in deps if isinstance(dep, str))
    return {key: values for key, values in groups.items() if values}, steps


def direct_python(path, text):
    """Only direct index declarations can grant Build access to a new dependency."""
    kind = (_kind(path) or (None, None))[1]
    if kind == "requirements":
        return python_profiles(path, text)[0]
    if path.name != "pyproject.toml":
        raise ValueError("Новая зависимость должна быть указана в pyproject.toml или requirements.")
    config = tomllib.loads(text)
    uv = _table(_table(config.get("tool")).get("uv"))
    if any(uv.get(key) for key in ("sources", "index", "index-url", "extra-index-url", "find-links")):
        raise ValueError("Для нестандартных источников нужна проверка человеком.")
    return {key: values for key, values in _python_groups(path, text)
            if (key == "main" or key.startswith(("extra:", "group:"))) and isinstance(values, list)}


def _describe(row, path):
    name = path.name.lower()
    if row["kind"] != "instructions":
        with path.open("rb") as stream:
            row["digest"] = hashlib.file_digest(stream, "sha256").hexdigest()
    if name == "package.json":
        manifest = _table(json.loads(path.read_text(encoding="utf-8-sig")))
        row["profiles"] = {key: sorted(k for k in _table(manifest[key]) if _label(k, "@/"))
                           for key in ("dependencies", "devDependencies", "optionalDependencies") if key in manifest}
        row["scripts"] = sorted(k for k in _table(manifest.get("scripts")) if _label(k, ":"))
    elif name == "cargo.toml":
        manifest = tomllib.loads(path.read_text(encoding="utf-8-sig"))
        row["profiles"] = {key: sorted(k for k in _table(manifest[key]) if _label(k))
                           for key in ("dependencies", "dev-dependencies", "build-dependencies") if key in manifest}
    elif row["kind"] in ("ci", "docker", "requirements") or name in ("pyproject.toml", "pipfile", "setup.cfg", "tox.ini"):
        groups, steps = python_profiles(Path(row["source"]), path.read_text(encoding="utf-8-sig"))
        row["profiles"] = {key: sorted({v for v in group if literal_requirement(v)}) for key, group in groups.items()}
        if steps:
            row["steps"] = steps


def inventory(workspace, item=None):
    """Order manifests by check location and language, without deciding which profiles to install."""
    root = Path(workspace).resolve(strict=True)
    item = item or {}
    rows = []
    for folder, files in _directories(root):
        # Discovery skips hidden folders. Only add the well-known workflows directory.
        workflows = folder / ".github" / "workflows"
        if folder == root and workflows.is_dir() and workflows.resolve() == workflows:
            try:
                files.update(p.relative_to(folder).as_posix() for p in workflows.iterdir())
            except OSError:
                pass
        for filename in files:
            path = folder / filename
            kind = _kind(path.relative_to(root))
            try:
                if not kind or not path.is_file() or path.resolve() != path or path.stat().st_nlink != 1:
                    continue
            except (OSError, RuntimeError):
                continue
            source = path.relative_to(root).as_posix()
            if sensitive(source):
                continue
            row = {"source": source, "language": kind[0], "kind": kind[1]}
            try:
                _describe(row, path)
            except (OSError, ValueError, RecursionError, OverflowError):
                row["unreadable"] = True
            rows.append(row)
    cwd = item.get("cwd", ".")
    language = canonical(item.get("language"))
    return sorted(rows, key=lambda row: (Path(row["source"]).parent.as_posix() != cwd,
                                         row["language"] not in (language, "shared"), row["source"]))
