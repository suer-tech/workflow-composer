"""Inspect proposed checks without importing project modules or running any tests."""
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tomllib

from .check_detection import discover


def redact(text):
    text = re.sub(r"(?is)-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----", "[redacted]", text)
    text = re.sub(r"(?i)(https?://)[^\s/]+@", r"\1[redacted]@", text)
    text = re.sub(r"(?i)\b(?:sk-[a-z0-9_-]{10,}|gh[pousr]_[a-z0-9_]{12,}|eyJ[\w-]+\.[\w-]+\.[\w-]+)\b", "[redacted]", text)
    text = re.sub(r"(?i)(\b(?:bearer|basic)\s+)\S+", r"\1[redacted]", text)
    return re.sub(r"""(?ix)(["']?(?:[\w-]*[_-])?(?:api[_-]?key|token|password|passwd|secret(?:[_-]?key)?|authorization|cookie|credentials?)["']?\s*[:=]\s*).+""",
                  r"\1[redacted]", text)


def validate_args(argv):
    if not isinstance(argv, list) or not argv or not argv[0] or not all(isinstance(s, str) and "\0" not in s for s in argv):
        raise ValueError("Invalid command argv")
    if any(redact(arg) != arg or re.fullmatch(r"(?i)--?(?:[\w-]*[-_])?(?:api-?key|token|secret|password|authorization)", arg)
           for arg in argv):
        raise ValueError("Уберите секреты из аргументов команды. Значения не записаны.")


def environment(folder):
    keys = "PATH PATHEXT SYSTEMROOT WINDIR SYSTEMDRIVE COMSPEC TMP TEMP TMPDIR HOME USERPROFILE LOCALAPPDATA APPDATA PROGRAMFILES LANG LC_ALL PIP_NO_INDEX PIP_FIND_LINKS".split()
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    env.update(PYTHONNOUSERSITE="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=os.pathsep.join(str(p) for p in (folder / "src", folder)
                                          if p.is_dir() and p.resolve().is_relative_to(folder.resolve())),
               PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_INPUT="1", GIT_TERMINAL_PROMPT="0")
    return env


def module_risk(path):
    try:
        tree = ast.parse(path.read_text("utf-8-sig"))
    except (SyntaxError, UnicodeError, OSError):
        return False

    def scan(node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            return False
        if isinstance(node, ast.If) and "__main__" in ast.unparse(node.test):
            return False
        if isinstance(node, ast.Call):
            fn = ast.unparse(node.func)
            if re.search(r"^(requests|httpx|urllib\.request|socket|boto3)\.|\.auth_check$|\.urlopen$|\.connect$|\.post$|^Langfuse$", fn):
                return True
            if fn == "print" and re.search(r"KEY|PASSWORD|SECRET|TOKEN", ast.unparse(node), re.I):
                return True
        return any(scan(n) for n in ast.iter_child_nodes(node))
    return scan(tree)


def _paths(folder):
    for base, dirs, names in os.walk(folder):
        dirs[:] = [n for n in dirs if not n.startswith(".") and n not in {"node_modules","dist","build","vendor","__pycache__"}
                   and (Path(base)/n).resolve().is_relative_to(folder)]
        for name in names:
            if re.match(r"^(?:test.*|.*_test|conftest)\.py$", name):
                path = Path(base)/name
                if path.resolve().is_relative_to(folder):
                    yield path


def requirements(folder):
    pyproject = folder / "pyproject.toml"
    if pyproject.is_file() and not pyproject.is_symlink():
        project = tomllib.loads(pyproject.read_text("utf-8-sig"))
        package = project.get("project", {})
        groups = package.get("optional-dependencies", {})
        extra = next((groups[g] for g in ("test","tests","dev") if g in groups), [])
        return [*package.get("dependencies", []), *extra], package.get("requires-python")
    deps = []
    for path in (folder/"requirements.txt",folder/"requirements-dev.txt"):
        if path.is_file() and not path.is_symlink():
            deps.extend(l.split("#",1)[0].strip() for l in path.read_text("utf8").splitlines()
                        if l.split("#",1)[0].strip())
    return deps, None


def inspect(root, cfg, commands, plan=""):
    root = Path(root).resolve()
    settings = cfg["phases"]["verify"]["settings"]
    language = settings.get("language")
    scripts = set(re.findall(r"(?m)^\s*(?:py|python3?|python\.exe)\s+([\w./-]+\.py)\b", plan))
    rows = []
    for purpose in settings["checks"]:
        checks = discover(root, purpose, None if language=="auto" else language, commands)
        if not checks:
            rows.append(dict(purpose=purpose, cwd=".", argv=[], source="Нужно согласовать команду"))
        for check in checks:
            validate_args(check["argv"])
            cwd = check.get("cwd",".")
            folder = (root/cwd).resolve()
            if not folder.is_relative_to(root):
                raise ValueError("Каталог проверки за пределами проекта")
            row = dict(purpose=purpose, cwd=cwd, argv=check["argv"], source=check.get("detected","Зарегистрирована"))
            rows.append(row)
            if check.get("language") != "python" or purpose != "test":
                continue
            risks = [str(p.relative_to(folder).as_posix()) for p in _paths(folder) if module_risk(p)]
            deps, version = requirements(folder)
            digest = hashlib.sha256(json.dumps(deps).encode()).hexdigest()
            row.update(risks=sorted(risks), python=version, dependencies=len(deps), signature=digest)
            row["packages"] = sorted(p.name for p in (folder/"src").iterdir()
                                     if p.is_dir() and p.name.isidentifier() and not p.name.startswith("_")
                                     ) if (folder/"src").is_dir() else []
            row["scripts"] = {}
            for name in sorted(scripts):
                path = (root/name).resolve()
                if not path.is_relative_to(root) or not path.is_file() or path.suffix!=".py":
                    continue
                code = path.read_bytes()
                if folder.name.encode() in code or folder==root:
                    row["scripts"][name] = hashlib.sha256(code).hexdigest()
    return rows


def preflight(ctx):
    """The owner chooses scope before the first write. Verify checks the same inputs again."""
    if "verify" not in ctx.state["phases"]:
        return
    if ctx.phase != "verify" and ctx.state.get("checks_prepared"):
        return
    rows = inspect(ctx.workspace, ctx.config, ctx.commands, ctx.read("plan.md"))
    choices = ctx.state.setdefault("check_choices", {})
    for row in rows:
        if not (row.get("risks") or row.get("scripts") or row.get("dependencies")):
            continue
        key = row["cwd"]
        signature = hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()
        if choices.get(key,{}).get("signature")==signature:
            continue
        actions = ["isolated_checks"]
        if row.get("scripts"):
            actions.insert(0,"project_runner")
        if row.get("risks"):
            if any(name.endswith("conftest.py") for name in row["risks"]):
                actions.remove("isolated_checks")
            actions.append("allow_integration")
        prompt = f"Выберите проверки для {key}. Будет создано отдельное окружение с зависимостями проекта."
        answer = ctx.ask("check_scope", prompt+" ["+signature[:8]+"]", actions, row)
        action = answer["action"]
        script = None
        if action=="project_runner":
            script = answer["args"].get("script") or next(iter(row["scripts"]))
            if script not in row["scripts"]:
                raise ValueError("Неизвестный скрипт проверки")
        choices[key] = dict(signature=signature, runner=script, source=row,
                            ignored=row["risks"] if action=="isolated_checks" else [])
        ctx.checkpoint()
    ctx.state["checks_prepared"] = True


def _check_env(root, signature):
    # Deep worktree paths exceed MAX_PATH when pip unpacks packages on Windows.
    local = os.environ.get("LOCALAPPDATA")
    if os.name == "nt" and local and Path(local).is_absolute():
        identity = hashlib.sha256((str(root) + "\0" + signature).encode()).hexdigest()[:24]
        return Path(local) / "WorkflowComposer" / "checks" / identity
    return root / ".wf-composer" / "check-envs" / signature[:20]


def isolated_test(ctx, item, choice, run):
    root = ctx.workspace.resolve()
    folder = (root / item.get("cwd",".")).resolve()
    deps, _ = requirements(folder)
    validate_args(["install", *deps])
    if any(d.startswith("-") or "://" in d or "@" in d for d in deps):
        raise ValueError("Нестандартные источники зависимостей требуют отдельного окружения проекта.")
    runner = choice["runner"]
    if not runner and "pytest" in item["argv"] and not any(re.match(r"(?i)pytest\b",d) for d in deps):
        deps.append("pytest")
    if hashlib.sha256(json.dumps(requirements(folder)[0]).encode()).hexdigest()!=choice["source"]["signature"]:
        raise ValueError("Изменились зависимости проекта. Повторите выбор проверок.")
    env = _check_env(root, choice["signature"])
    if env.resolve()!=env:
        raise ValueError("Проверьте путь окружения")
    python = env/("Scripts/python.exe" if os.name=="nt" else "bin/python")
    def checked(argv, timeout=300):
        result = run(folder,argv,timeout)
        if result["exit_code"] != 0:
            raise RuntimeError("Окружение проверок не готово. " + (result["error"] or result["output"])[-1200:])
        return result["output"]
    if not python.is_file():
        checked([sys.executable,"-I","-m","venv",str(env)])
    if not (env/"ready").exists():
        if deps:
            checked([str(python),"-I","-m","pip","install",*deps],900)
        checked([str(python),"-I","-m","pip","check"])
        (env/"ready").touch()
    probe = """import sys,importlib.util,pathlib,json
root=pathlib.Path.cwd().resolve()
out={'python':sys.version.split()[0],'interpreter':sys.executable,'packages':{}}
for name in sys.argv[1:]:
 s=importlib.util.find_spec(name)
 paths=list(s.submodule_search_locations or [s.origin]) if s else []
 out['packages'][name]=paths
 if not paths or any(not pathlib.Path(p).resolve().is_relative_to(root) for p in paths): sys.exit('Wrong package origin: '+name)
print(json.dumps(out))"""
    info = json.loads(checked([str(python),"-c",probe,*choice["source"]["packages"]]))
    if runner:
        path = (root/runner).resolve()
        if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest()!=choice["source"]["scripts"][runner]:
            raise RuntimeError("Скрипт изменился после согласования")
        return [str(python),str(path)],info
    argv = [str(python),*item["argv"][1:]]
    if choice["ignored"]:
        if "pytest" not in argv:
            raise ValueError("Нужен изолированный проектный скрипт")
        argv.extend("--ignore="+p for p in choice["ignored"])
        info["excluded"] = choice["ignored"]
    return argv,info
