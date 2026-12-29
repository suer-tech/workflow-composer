"""Install declared dependencies only in the task's isolated check environment."""

import base64
import hashlib
import json
import os
import shutil
import tempfile
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

from packaging.requirements import Requirement
from packaging.utils import parse_wheel_filename
from packaging.version import Version

from . import check_safety, environment_sources, git_ops
from .check_detection import package_name
from .redaction import mask


def _name(value):
    if (not isinstance(value, str) or not value or not value.isascii()
            or not value[0].isalnum() or not value[-1].isalnum() or package_name(value) != value.lower()):
        raise ValueError("Укажите только имя пакета без версии и параметров.")
    return "-".join(value.lower().replace("_", " ").replace("-", " ").replace(".", " ").split())


def _contents(ctx, source):
    root = ctx.workspace.resolve(strict=True)
    if (not isinstance(source, str) or "\\" in source or ":" in source or "\0" in source
            or any(p.casefold() in ("", ".", "..", ".git", ".wf-composer", "node_modules")
                   or p.rstrip(". ") != p for p in source.split("/"))):
        raise ValueError("Укажите относительный путь от корня проекта.")
    path = root / source
    if (not path.is_file() or path.resolve() != path or not path.is_relative_to(root)
            or path.stat().st_nlink != 1):
        raise ValueError("Нужен файл проекта без ссылок.")
    base = ctx.task.get("base_sha")
    if not base or len(base) not in (40, 64) or any(c not in "0123456789abcdef" for c in base):
        raise ValueError("Не определена исходная ревизия проекта.")
    entry = git_ops._line(root, "ls-tree", base, "--", source).split()
    if entry and (len(entry) < 3 or entry[0] not in ("100644", "100755") or entry[1] != "blob"):
        raise ValueError("В исходной ревизии нужен обычный файл.")
    baseline = git_ops._git(root, "cat-file", "blob", entry[2]).stdout if entry else None
    return baseline, path.read_bytes()


def _baseline(ctx, source):
    baseline, current = _contents(ctx, source)
    if baseline is None:
        raise ValueError("Файл отсутствует в исходной ревизии проекта.")
    if baseline.replace(b"\r\n", b"\n") != current.replace(b"\r\n", b"\n"):
        raise ValueError("Файл зависимостей изменился после начала задачи.")
    return baseline.decode("utf-8-sig")


def _select(profiles, package):
    found = set()
    for item in (entry for group in profiles.values() for entry in group):
        item = item.strip()
        name = package_name(item)
        if not name or not name[0].isalnum() or _name(name) != package:
            continue
        # A requirement must be a single distribution, never a path, URL, option or command.
        if not environment_sources.literal_requirement(item):
            raise ValueError("Разрешены только обычные зависимости индекса пакетов.")
        check_safety.validate_args([item])
        found.add(item)
    if len(found) != 1:
        raise ValueError("Нет однозначной декларации пакета в указанном файле.")
    return found.pop()


def _requirement(ctx, source, package):
    profiles, _ = environment_sources.python_profiles(Path(source), _baseline(ctx, source))
    return _select(profiles, package)


def _project_manifest(ctx, source):
    baseline, current = _contents(ctx, source)
    if baseline is None and not git_ops._git(ctx.workspace, "--no-literal-pathspecs", "check-ignore", "-q",
                                            "--", source, codes=(0, 1)).returncode:
        raise ValueError("Новый файл зависимостей исключён из Git.")
    return ((baseline or b"").decode("utf-8-sig"), current.decode("utf-8-sig"), hashlib.sha256(current).hexdigest())


def _python_addition(ctx, folder, proposal):
    source, package = proposal["source"], _name(proposal["package"])
    path = Path(source)
    if path.parent not in (folder, folder / "requirements") or (path.name == "pyproject.toml" and path.parent != folder):
        raise ValueError("Нужен прямой манифест каталога проверки.")
    old, current, digest = _project_manifest(ctx, source)
    baseline = environment_sources.direct_python(path, old)
    updated = environment_sources.direct_python(path, current)
    for key, entries in baseline.items():
        if not set(entries).issubset(updated.get(key, ())):
            raise ValueError("Изменение ранее объявленных зависимостей не разрешено.")
        if any(_name(package_name(v)) == package for v in entries if package_name(v)):
            raise ValueError("Пакет уже объявлен в исходной ревизии.")
    for key, entries in updated.items():
        if any(not environment_sources.literal_requirement(v) for v in set(entries) - set(baseline.get(key, ())) if v):
            raise ValueError("Допустимы только прямые зависимости индекса пакетов.")
    return {"new_declaration": True, "source": source, "digest": digest, "package": package,
                "requirement": _select(updated, package)}


def _addition(ctx, item, proposal):
    if (getattr(ctx, "phase", None) != "build" or "build" not in ctx.state.get("phases", ())
            or not ctx.run_id or not isinstance(proposal, dict) or set(proposal) != {"source", "package", "reason"}
            or not all(isinstance(v, str) and v.strip() and "\0" not in v for v in proposal.values())):
        raise ValueError("Новые зависимости доступны только исполнителю Build в рабочей копии задачи.")
    root = ctx.workspace.resolve(strict=True)
    if (Path(ctx.task["worktree"]) != root or Path(ctx.state["project_root"]).resolve() == root
            or not (root / ".git").is_file() or (root / ".git").is_symlink()):
        raise ValueError("Нужна отдельная рабочая копия задачи.")
    git_ops.check_run_workspace(ctx.engine.store, ctx.task["id"], ctx.run_id, root)
    folder = Path(item.get("cwd", "."))
    if folder.is_absolute() or folder.drive or (root / folder).resolve(strict=True) != root / folder:
        raise ValueError("Каталог проверки изменился.")
    if item.get("language") == "python" and item["argv"][:2] == ["python", "-m"]:
        return _python_addition(ctx, folder, proposal)
    if item.get("language") == "javascript" and item["argv"][:1] == ["npm"]:
        return _npm_addition(ctx, folder, proposal)
    raise ValueError("Для этой команды добавление зависимостей недоступно.")


def new_declaration(ctx, item, proposal):
    """Pre-check before the first Build check. Installation repeats it against the current files."""
    try:
        _addition(ctx, item, proposal)
        return True
    except (ValueError, RuntimeError, OSError, TypeError, KeyError, AttributeError):
        return False


def _venv(ctx, item, choice):
    relative = item.get("cwd", ".")
    if (not choice or item.get("language") != "python" or choice.get("runner")
            or ctx.state.get("check_choices", {}).get(relative) != choice):
        raise ValueError("Нет согласованного изолированного окружения проверки.")
    env = check_safety.environment_path(ctx, choice)
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    config = env / "pyvenv.cfg"
    if (env.resolve() != env or not python.is_file() or python.parent.resolve() != python.parent
            or (os.name == "nt" and python.resolve() != python)
            or not config.is_file() or config.resolve() != config or not (env / "ready").is_file()):
        raise ValueError("Изолированное окружение не готово.")
    settings = {k.strip().lower(): v.strip().lower() for k, _, v in
                    (line.partition("=") for line in config.read_text("utf-8").splitlines())}
    if settings.get("include-system-site-packages") != "false":
        raise ValueError("В окружении доступны системные пакеты.")
    return env, str(python)


def _npm_name(value):
    if not isinstance(value, str) or not value.isascii() or mask(value) != value:
        raise ValueError("Некорректное имя пакета npm.")
    parts = value[1:].split("/") if value.startswith("@") else [value]
    if (len(parts) != (2 if value.startswith("@") else 1)
            or any(not p or not p[0].isalnum() or package_name(p) != p for p in parts)):
        raise ValueError("Укажите имя пакета npm без версии.")
    return value


_NPM_FIELDS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")


def _npm_lock(manifest, lock, package):
    # Inspect the entire graph, since npm ci restores all dependencies together.
    packages = lock.get("packages", {})
    if (lock.get("lockfileVersion") not in (2, 3) or "" not in packages
            or manifest.get("workspaces") or manifest.get("overrides") or not isinstance(packages, dict)):
        raise ValueError("Нужен автономный package-lock.json v2 или v3.")
    declared = False
    for record in [manifest, *packages.values()]:
        for field in _NPM_FIELDS:
            for name, spec in record.get(field, {}).items():
                _npm_name(name)
                if not isinstance(spec, str) or not spec.isascii() or spec.strip().startswith(".") or any(
                        not (c.isalnum() or c in ".+~^<>=*|- ") for c in spec):
                    raise ValueError("Нестандартный источник пакета npm.")
                if record is manifest and name == package and packages[""].get(field, {}).get(name) == spec:
                    declared = True
    for path, entry in packages.items():
        if not path:
            continue
        if not path.startswith("node_modules/") or entry.get("link"):
            raise ValueError("Локальные зависимости npm не поддерживаются.")
        name = [_npm_name(p) for p in path[len("node_modules/"):].split("/node_modules/")][-1]
        version = entry["version"]
        if not version.isascii() or not all(c.isalnum() or c in ".-+" for c in version):
            raise ValueError("Некорректная версия в package-lock.json.")
        tarball = name.split("/")[-1] + "-" + version + ".tgz"
        integrity = entry.get("integrity", "")
        if (entry.get("resolved") != f"https://registry.npmjs.org/{name}/-/{tarball}"
                or not integrity.startswith("sha512-")
                or len(base64.b64decode(integrity[7:], validate=True)) != 64):
            raise ValueError("Нужны пакеты реестра npm с проверяемой целостностью.")
    if not declared or "node_modules/" + package not in packages:
        raise ValueError("Нет прямой зависимости одновременно в package.json и package-lock.json.")
    # A v2 lockfile can carry a second, legacy dependency graph. Use only the validated graph.
    return {"lockfileVersion": 3, "packages": packages}


def _npm_json(text):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("Повторяющийся ключ в манифесте npm.")
        return data
    return json.loads(text, object_pairs_hook=unique)


def _graph(packages):
    return {path: [entry[key] for key in ("version", "integrity", "resolved")]
            for path, entry in packages.items() if path}


def _digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def _prior_npm(ctx, folder):
    record = ctx.state.get("managed_npm", {}).get(folder.as_posix())
    return record if record and record["run"] == ctx.run_id else None


def _reachable(packages, start=""):
    """Resolve lockfile links using npm's nested and hoisted node_modules locations."""
    seen, pending = set(), [start]
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        for field in _NPM_FIELDS:
            for name in packages[path].get(field, {}):
                parent = path
                while True:
                    candidate = (parent + "/" if parent else "") + "node_modules/" + name
                    if candidate in packages:
                        pending.append(candidate)
                        break
                    if not parent:
                        break
                    parent = parent.rpartition("/node_modules/")[0]
    return seen


def _npm_addition(ctx, folder, proposal):
    package, source = _npm_name(proposal["package"]), proposal["source"]
    if source != (folder / "package-lock.json").as_posix():
        raise ValueError("Для новой зависимости npm нужен обновлённый package-lock.json.")
    base_text, text, digest = _project_manifest(ctx, (folder / "package.json").as_posix())
    old_lock, lock_text, lock_digest = _project_manifest(ctx, source)
    if old_lock == lock_text:
        raise ValueError("Требуется обновить package-lock.json.")
    base = _npm_json(base_text) if base_text else {}
    manifest = _npm_json(text)
    packages = _npm_lock(manifest, _npm_json(lock_text), package)["packages"]
    managed = _prior_npm(ctx, folder)
    if managed:
        base = managed["direct"]
    additions = []
    for key in _NPM_FIELDS:
        previous, current = base.get(key, {}), manifest.get(key, {})
        if (package in previous or current != packages[""].get(key, {})
                or any(current.get(name) != spec for name, spec in previous.items())):
            raise ValueError("Уже объявленные пакеты npm нельзя менять автоматически.")
        additions.extend(current.keys() - previous.keys())
    if additions != [package] or package in manifest.get("peerDependencies", {}):
        raise ValueError("Нужна одна новая прямая зависимость npm.")
    previous = _graph(_npm_json(old_lock)["packages"]) if old_lock else {}
    graph = _graph(packages)
    if managed:
        # Include the dependency trees of earlier additions made in this same Build.
        prior_paths = _reachable({**packages, "": base})
        previous = {p: v for p, v in graph.items() if p in prior_paths}
        if _digest(previous) != managed["graph"]:
            raise ValueError("Изменились ранее установленные пакеты npm.")
    if any(graph.get(path) != value for path, value in previous.items()):
        raise ValueError("Версии и источники существующих пакетов npm должны сохраниться.")
    if set(packages) - _reachable(packages):
        raise ValueError("В package-lock.json найдены посторонние пакеты.")
    if previous and (graph.keys() - previous.keys()) - _reachable(packages, "node_modules/" + package):
        raise ValueError("В package-lock.json есть изменения вне новой зависимости.")
    version = packages["node_modules/" + package]["version"]
    return {"new_declaration": True, "source": source, "package": package, "version": version,
                "digest": digest, "lock_digest": lock_digest, "requirement": package + "@" + version}


def _npm_command(root):
    binary = shutil.which("npm")
    if not binary:
        raise ValueError("npm недоступен.")
    paths = [Path(binary).resolve(strict=True)]
    if os.name == "nt":
        paths = [Path(shutil.which("node") or "").resolve(strict=True),
                 paths[0].parent / "node_modules/npm/bin/npm-cli.js"]
    if any(not p.is_file() or p.resolve().is_relative_to(root) for p in paths):
        raise ValueError("Нужен установленный вне рабочего дерева npm.")
    return list(map(str, paths))


def _npm_stamp(tree):
    """Only trees published by this run and untouched since publication can be replaced."""
    meta = tree.stat()
    if tree.resolve() != tree or not tree.is_dir():
        raise ValueError("Нужен каталог node_modules без ссылок.")
    digest = hashlib.sha256()
    for path in sorted(tree.rglob("*")):
        name = path.relative_to(tree).as_posix()
        if path.is_symlink() or path.is_junction():
            if path.parent.name != ".bin" or os.path.isabs(os.readlink(path)) or not path.resolve().is_relative_to(tree):
                raise ValueError("Обнаружена внешняя ссылка в node_modules.")
            value = "link:" + os.readlink(path)
        elif path.is_dir():
            value = "dir"
        elif path.is_file() and path.stat().st_nlink == 1:
            with path.open("rb") as stream:
                value = hashlib.file_digest(stream, "sha256").hexdigest()
        else:
            raise ValueError("Нестандартный файл в node_modules.")
        digest.update(json.dumps([name, value]).encode())
    return [meta.st_dev, meta.st_ino, digest.hexdigest()]


def _publish_npm(tree, target, prior):
    if not prior:
        if os.path.lexists(target):
            raise ValueError("Каталог проверки изменился.")
        tree.rename(target)
        return
    if _npm_stamp(target) != prior["tree"]:
        raise ValueError("Прежний node_modules изменился, замена отменена.")
    # Keep the old tree outside the temporary npm stage until the rename succeeds.
    backup = Path(tempfile.mkdtemp(prefix="wf-npm-previous-", dir=tree.parent.parent)) / "node_modules"
    target.rename(backup)
    try:
        tree.rename(target)
    except OSError:
        if not os.path.lexists(target):
            backup.rename(target)
            backup.parent.rmdir()
        raise
    shutil.rmtree(backup.parent)


def _install_npm(ctx, item, choice, proposal, result, run):
    package = result["package"] = _npm_name(proposal["package"])
    root = ctx.workspace.resolve(strict=True)
    if (choice is not None or item["argv"][:1] != ["npm"] or not (root / ".git").is_file()
            or Path(ctx.task["worktree"]) != root or Path(ctx.state["project_root"]).resolve() == root):
        raise ValueError("Установка npm доступна только в отдельной рабочей копии Composer.")
    git_ops._check_binding(Path(ctx.state["project_root"]), ctx.task)
    folder = root / item.get("cwd", ".")
    relative = folder.relative_to(root)
    if (proposal["source"] != (relative / "package-lock.json").as_posix()
            or folder.resolve() != folder or "node_modules" in relative.parts):
        raise ValueError("Нужен package-lock.json каталога проверки.")
    target = folder / "node_modules"
    adding = result.get("new_declaration")
    prior = _prior_npm(ctx, relative) if adding else None
    if os.path.lexists(target) and (not prior or _npm_stamp(target) != prior["tree"]):
        raise ValueError("Существующий node_modules не заменяется.")
    if not os.path.lexists(target):
        prior = None
    path = (relative / "node_modules").as_posix()
    # check-ignore rejects Git's literal pathspec magic, including the global flag.
    if (git_ops._git(root, "--no-literal-pathspecs", "check-ignore", "-q", "--", path + "/", codes=(0, 1)).returncode
            or git_ops._line(root, "ls-files", "--", path)):
        raise ValueError("Каталог node_modules должен исключаться из Git.")
    name = (relative / "package.json").as_posix()
    def read(source, key):
        if not adding:
            return _npm_json(_baseline(ctx, source))
        _, current, digest = _project_manifest(ctx, source)
        if digest != result[key]:
            raise ValueError("Декларация npm изменилась.")
        return _npm_json(current)
    manifest = read(name, "digest")
    lock = _npm_lock(manifest, read(proposal["source"], "lock_digest"), package)
    entry = lock["packages"]["node_modules/" + package]
    result.update(source=proposal["source"], version=entry["version"], requirement=package + "@" + entry["version"])
    direct = {key: manifest[key] for key in _NPM_FIELDS if key in manifest}
    # Run outside the checkout so npm cannot load project configuration or overwrite a prior tree.
    with tempfile.TemporaryDirectory(prefix="wf-npm-", dir=root.parent) as tmp:
        stage = Path(tmp)
        for filename, data in (("package.json", direct), ("package-lock.json", lock)):
            (stage / filename).write_text(json.dumps(data), encoding="utf-8")
        for config in ("userconfig", "globalconfig"):
            (stage / config).touch()
        command = [*_npm_command(root), "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--include=dev",
                   "--registry=https://registry.npmjs.org/", "--userconfig=" + str(stage / "userconfig"),
                   "--globalconfig=" + str(stage / "globalconfig"), "--cache=" + str(stage / "cache")]
        reply = run(stage, command, 900)
        if reply["exit_code"] != 0:
            raise RuntimeError(mask(reply.get("error") or reply.get("output") or "npm ci failed", address="[адрес скрыт]"))
        tree = stage / "node_modules"
        if tree.resolve() != tree or not (tree / package / "package.json").is_file():
            raise ValueError("Пакет не установлен.")
        stamp = _npm_stamp(tree)
        installed = _npm_json((tree / package / "package.json").read_text(encoding="utf-8-sig"))
        if installed.get("name") != package or installed.get("version") != entry["version"]:
            raise ValueError("Установленный пакет не совпадает с package-lock.json.")
        git_ops._check_binding(Path(ctx.state["project_root"]), ctx.task)
        if (folder.resolve() != folder or manifest != read(name, "digest")
                or lock != _npm_lock(manifest, read(proposal["source"], "lock_digest"), package)):
            raise ValueError("Каталог проверки изменился.")
        if adding and _addition(ctx, item, proposal) != {k: v for k, v in result.items() if k != "status"}:
            raise ValueError("Декларация изменилась в ходе установки.")
        _publish_npm(tree, target, prior)
        if getattr(ctx, "run_id", None):
            ctx.state.setdefault("managed_npm", {})[relative.as_posix()] = {
                "run": ctx.run_id, "tree": stamp, "direct": direct, "graph": _digest(_graph(lock["packages"]))}
    return dict(result, status="installed", output="Зависимости восстановлены из package-lock.json без скриптов.")


def _lock_wheels(report, requirement, installed):
    """Freeze a dry run to the concrete PyPI wheels, including their transitive dependencies."""
    spec = Requirement(requirement)
    selected, lines, pins = _name(spec.name), [], {}
    for package in report["install"]:
        metadata, download = package["metadata"], package["download_info"]
        name, version = _name(metadata["name"]), Version(metadata["version"])
        url = download["url"]
        target = urlsplit(url)
        digest = download["archive_info"]["hashes"]["sha256"]
        if (package.get("is_direct") or name in pins or name in installed
                or not url.startswith("https://files.pythonhosted.org/packages/")
                or not url.isascii() or any(not (c.isalnum() or c in ".-_+/") for c in url[8:])
                or ".." in target.path.split("/") or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)):
            raise ValueError("Допустимы только новые колёса PyPI с SHA-256.")
        distribution, wheel_version, _, _ = parse_wheel_filename(target.path.rsplit("/", 1)[-1])
        if distribution != name or wheel_version != version or bool(package["requested"]) != (name == selected):
            raise ValueError("Состав загрузки не соответствует запросу пакета.")
        lines.append(f"{name} @ {url} --hash=sha256:{digest}")
        pins[name] = str(version)
    if selected not in pins or not spec.specifier.contains(pins[selected], prereleases=True):
        raise ValueError("Версия не соответствует декларации проекта.")
    return "\n".join(lines), pins


def install_dependency(ctx, item, choice, proposal, run, *, allow_new=False):
    """The model names a project declaration. Only Composer constructs the command."""
    result = {"status": "blocked", "package": ""}
    try:
        if not isinstance(proposal, dict) or set(proposal) != {"package", "source", "reason"}:
            raise ValueError("Нужны имя пакета, файл зависимостей и обоснование.")
        if not isinstance(proposal["reason"], str) or not proposal["reason"].strip():
            raise ValueError("Отсутствует обоснование установки.")
        if allow_new:
            result.update(_addition(ctx, item, proposal))
        if item.get("language") == "javascript":
            return _install_npm(ctx, item, choice, proposal, result, run)
        package = _name(proposal["package"])
        if mask(package) != package:
            raise ValueError("Некорректное имя пакета.")
        result["package"] = package
        env, python = _venv(ctx, item, choice)
        requirement = result.get("requirement") or _requirement(ctx, proposal["source"], package)
        result.update(requirement=requirement, source=proposal["source"])
        pip = [python, "-I", "-m", "pip", "--isolated", "--require-virtualenv",
               "--disable-pip-version-check", "--no-input"]

        def invoke(*args):
            reply = run(env, [*pip, *args], 900 if args[0] == "install" else 60)
            if reply["exit_code"] != 0 or reply.get("truncated"):
                detail = reply.get("error") or reply.get("output") or "Нет полного результата команды."
                raise RuntimeError(mask(detail, address="[адрес скрыт]"))
            return reply["output"]

        # Pin the current environment so pip cannot silently replace an earlier dependency.
        installed = json.loads(invoke("list", "--format=json", "--local"))
        with tempfile.TemporaryDirectory(prefix="wf-dependency-") as directory:
            constraints = Path(directory) / "constraints.txt"
            pins = []
            for record in installed:
                name, version = _name(record["name"]), record["version"]
                if name == package:
                    raise ValueError("Пакет уже установлен. Автоматическая замена версии запрещена.")
                if not version.isascii() or not all(c.isalnum() or c in ".!+-_" for c in version):
                    raise ValueError("Не удалось зафиксировать установленные версии.")
                pins.append(f"{name}=={version}")
            constraints.write_text("\n".join(pins), encoding="utf-8")
            args = ["--only-binary=:all:", "--constraint", str(constraints)]
            if allow_new:
                report = Path(directory) / "report.json"
                invoke("install", "--dry-run", "--report", str(report), *args,
                       "--no-cache-dir", "--index-url", "https://pypi.org/simple", "--", requirement)
                versions = {_name(r["name"]): r["version"] for r in installed}
                lines, additions = _lock_wheels(json.loads(report.read_text("utf-8")), requirement, versions)
                locked = Path(directory) / "locked.txt"
                locked.write_text(lines, encoding="utf-8")
                if _addition(ctx, item, proposal) != {k: v for k, v in result.items() if k != "status"}:
                    raise ValueError("Декларация изменилась в ходе подготовки.")
                invoke("install", "--no-index", "--only-binary=:all:", "--no-deps", "--require-hashes",
                       "--no-cache-dir", "-r", str(locked))
                current = {_name(r["name"]): r["version"] for r in json.loads(invoke("list", "--format=json", "--local"))}
                if current != {**versions, **additions}:
                    raise RuntimeError("Установленные версии отличаются от согласованного набора.")
                if _addition(ctx, item, proposal) != {k: v for k, v in result.items() if k != "status"}:
                    raise RuntimeError("Декларация изменилась в ходе установки.")
                result.update(version=additions[package], registry="https://pypi.org/simple", versions=additions)
            else:
                invoke("install", *args, "--", requirement)
        invoke("check")
        return dict(result, status="installed", output="Пакет установлен, pip check прошёл.")
    except RuntimeError as exc:
        return dict(result, status="failed", output=str(exc))
    except (OSError, KeyError, TypeError, AttributeError, UnicodeError, json.JSONDecodeError, tomllib.TOMLDecodeError):
        return dict(result, output="Не удалось проверить декларацию или окружение.")
    except ValueError as exc:
        return dict(result, output=mask(str(exc), address="[адрес скрыт]"))
