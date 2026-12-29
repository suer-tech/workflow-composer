"""Inspect proposed checks without importing project modules or running any tests."""
import ast
import hashlib
import json
import os
from pathlib import Path
import shlex
import sys
import tomllib

from . import ocr_runtime
from .check_detection import discover, package_name
from .redaction import mask as redact


def _private_option(arg):
    # A separate value after a credential flag is sensitive even if it is an opaque string.
    if not arg.startswith("-"):
        return False
    name = arg.partition("=")[0].lstrip("-").casefold().replace("-", "_")
    private = ("api_key", "apikey", "token", "secret", "secret_key", "password", "passwd",
               "authorization", "cookie", "credential", "credentials")
    return any(name == key or name.endswith("_" + key) for key in private)


def validate_args(argv):
    if not isinstance(argv, list) or not argv or not argv[0] or not all(isinstance(s, str) and "\0" not in s for s in argv):
        raise ValueError("Invalid command argv")
    if any(redact(arg) != arg or _private_option(arg) for arg in argv):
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
            if (fn.startswith(("requests.", "httpx.", "urllib.request.", "socket.", "boto3."))
                    or isinstance(node.func, ast.Attribute) and node.func.attr in {"auth_check", "urlopen", "connect", "post"}
                    or fn == "Langfuse"):
                return True
            if fn == "print":
                # Conservative import-time warning for values that may expose environment secrets.
                expression = ast.unparse(node).upper()
                if any(marker in expression for marker in ("KEY", "PASSWORD", "SECRET", "TOKEN")):
                    return True
        return any(scan(n) for n in ast.iter_child_nodes(node))
    return scan(tree)


def _paths(folder):
    for base, dirs, names in os.walk(folder):
        dirs[:] = [n for n in dirs if not n.startswith(".") and n not in {"node_modules","dist","build","vendor","__pycache__"}
                   and (Path(base)/n).resolve().is_relative_to(folder)]
        for name in names:
            if name.endswith(".py") and (name.startswith("test") or name.endswith("_test.py") or name == "conftest.py"):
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
    scripts = set()
    for line in plan.splitlines():
        try:
            words = shlex.split(line.strip().strip("`"), comments=True, posix=False)
        except ValueError:
            continue
        if len(words) >= 2 and words[0] in {"py", "python", "python3", "python.exe"}:
            script = words[1].strip("'\"")
            if (script.endswith(".py") and not script.startswith(("-", "/", "\\"))
                    and all(c.isalnum() or c in "_ .-/" for c in script)
                    and ".." not in script.split("/")):
                scripts.add(script)
    rows = []
    for purpose in settings["checks"]:
        checks = discover(root, purpose, None if language=="auto" else language, commands, directory=settings.get("directory"),preferences=settings)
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
            row["risk_files"]={path:hashlib.sha256((folder/path).read_bytes()).hexdigest() for path in risks}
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


def preflight(ctx, *, refresh=False):
    """The owner chooses scope before the first write. Verify checks the same inputs again."""
    if "verify" not in ctx.state["phases"]:
        return
    if not refresh and ctx.phase != "verify" and ctx.state.get("checks_prepared"):
        return
    rows = inspect(ctx.workspace, ctx.config, ctx.commands, ctx.read("plan.md"))
    ctx.profile_inspected = True
    choices = ctx.state.setdefault("check_choices", {})
    # Remember dependency text before Build edits any declarations. Only receipts
    # from the validated installer can extend this exact profile without a new prompt.
    declarations = ctx.state.setdefault("check_declarations", {})
    for check in rows:
        if check.get("signature"):
            key = check["cwd"]
            declarations.setdefault(key, requirements(ctx.workspace / key)[0])
    for row in rows:
        if not (row.get("risks") or row.get("scripts") or row.get("dependencies")
                or ctx.state.get("factory",{}).get("ocr_proof") and row["purpose"]=="test" and row.get("signature")):
            continue
        key = row["cwd"]
        policy=ctx.state.get("factory",{})
        previous = choices.get(key, {})
        # Keep a running task's pre-versioning environment until its run ends.
        versioned = policy.get("ocr_proof") and (not previous or "docker_python" in previous)
        version = ocr_runtime.docker_python(ctx.workspace.resolve() / key) if versioned else None
        profile={"inspection":rows,"verify":ctx.config["phases"]["verify"]["settings"],
                 "isolation":2,"ocr_proof":policy.get("ocr_proof",False)}
        if version:
            profile["docker_python"] = version
        if profile["ocr_proof"]:
            if profile["verify"].get("incident_replay"):
                profile["replay"] = hashlib.sha256(Path(__file__).with_name("ocr_replay_runner.py").read_bytes()).hexdigest()
            profile.update(runner=hashlib.sha256(Path(__file__).with_name("ocr_proof_runner.py").read_bytes()).hexdigest(),
                           coverage=">=7.6,<8")
        signature = hashlib.sha256(json.dumps(profile,sort_keys=True).encode()).hexdigest()
        if choices.get(key,{}).get("signature")==signature:
            continue
        if (previous.get("adopted_addition") and previous.get("source") == row and
                not previous.get("runner") and previous.get("docker_python") == version and
                previous.get("approved_inspection") == rows):
            previous.setdefault("environment_key", previous["signature"])
            previous.update(signature=signature)
            previous.pop("adopted_addition")
            continue
        actions = ["isolated_checks"]
        if row.get("scripts"):
            actions.insert(0,"project_runner")
        if row.get("risks"):
            if any(name.endswith("conftest.py") for name in row["risks"]):
                actions.remove("isolated_checks")
            actions.append("allow_integration")
        prompt = f"Выберите проверки для {key}. Будет создано отдельное окружение с зависимостями проекта."
        remember=policy.get("trust_checks") and "isolated_checks" in actions
        if policy.get("ocr_proof"):
            if "isolated_checks" not in actions:
                raise ValueError("Для отчёта OCR нужна изоляция тестов. Проверьте conftest.py")
            actions=["isolated_checks"]
            prompt+=" Включены сбор покрытия coverage.py и проверка ветвей OCR."
            if profile.get("replay"):
                prompt += " Локальное воспроизведение OCR использует исходный текст и архивные ответы на базе и дереве правок."
            if version:
                prompt += f" Python {version} из Dockerfile."
        trusted=False
        if remember:
            from contextlib import closing
            with closing(ctx.engine.store.connect()) as db:
                trusted=db.execute("""SELECT 1 FROM factory_trust WHERE project_id=? AND scope=? AND signature=?""",
                                   (ctx.task["project_id"],key,signature)).fetchone()
            actions.append("trust_isolated")
        if trusted:
            action="isolated_checks"
            ctx.checkpoint("trusted_checks",{"text":"Разрешённый профиль "+key+" · "+signature[:12]})
        else:
            answer = ctx.ask("check_scope", prompt+" ["+signature[:8]+"]", actions, row)
            action = answer["action"]
            if action=="trust_isolated" and remember:
                with ctx.engine.store.transaction() as db:
                    db.execute("INSERT OR REPLACE INTO factory_trust VALUES(?,?,?)",(ctx.task["project_id"],key,signature))
                action="isolated_checks"
        script = None
        if action=="project_runner":
            script = answer["args"].get("script") or next(iter(row["scripts"]))
            if script not in row["scripts"]:
                raise ValueError("Неизвестный скрипт проверки")
        declarations[key] = requirements(ctx.workspace / key)[0]
        choices[key] = dict(signature=signature, runner=script, source=row, approved_inspection=rows,
                            ignored=row["risks"] if action=="isolated_checks" else [])
        if versioned:
            choices[key]["docker_python"] = version
        # Updating the OCR proof runner requires fresh authorization, not a second
        # multi-gigabyte environment in the same worktree with identical dependencies.
        if (profile["ocr_proof"] and action == "isolated_checks" and previous.get("signature")
                and not previous.get("runner") and previous.get("source") == row
                and previous.get("docker_python") == version
                and previous.get("ignored") == choices[key]["ignored"]):
            choices[key]["environment_key"] = previous.get("environment_key") or previous["signature"]
        ctx.checkpoint()
    ctx.state["checks_prepared"] = True


def _check_env(root, signature, data_dir=None):
    # Deep worktree paths exceed MAX_PATH when pip unpacks packages on Windows.
    local = os.environ.get("LOCALAPPDATA")
    if os.name == "nt" and local and Path(local).is_absolute():
        identity = hashlib.sha256((str(root) + "\0" + signature).encode()).hexdigest()[:24]
        default = Path(local) / "WorkflowComposer" / "checks" / identity
        # Worktrees and their environments can be on a much larger data drive.
        # Keep the original absolute path of any existing, non-relocatable venv.
        if data_dir is not None and root.parent == data_dir / "worktrees":
            nearby = data_dir / "venvs" / identity
            if (not default.exists() and nearby.drive != default.drive
                    and len(str(nearby)) <= max(80, len(str(default)))):
                return nearby
        return default
    return root / ".wf-composer" / "check-envs" / signature[:20]


def environment_path(ctx, choice):
    store = getattr(getattr(ctx, "engine", None), "store", None)
    db_path = getattr(store, "db_path", None)
    data_dir = Path(db_path).resolve().parent if db_path else None
    return _check_env(ctx.workspace.resolve(), choice.get("environment_key") or choice["signature"], data_dir)


def isolated_test(ctx, item, choice, run, *, empty_profile=False):
    root = ctx.workspace.resolve()
    folder = (root / item.get("cwd",".")).resolve()
    deps, _ = requirements(folder)
    if empty_profile:
        deps = []
    validate_args(["install", *deps])
    if any(d.startswith("-") or "://" in d or "@" in d for d in deps):
        raise ValueError("Нестандартные источники зависимостей требуют отдельного окружения проекта.")
    runner = choice["runner"]
    version = None
    if getattr(ctx,"state",{}).get("factory",{}).get("ocr_proof"):
        deps.append("coverage>=7.6,<8")
        if "docker_python" in choice:
            version = choice["docker_python"]
            if ocr_runtime.docker_python(folder) != version:
                raise ValueError("Изменилась версия Python в Dockerfile. Повторите выбор проверок.")
    if not runner and "pytest" in item["argv"] and not any(package_name(d) == "pytest" for d in deps):
        deps.append("pytest")
    if hashlib.sha256(json.dumps(requirements(folder)[0]).encode()).hexdigest()!=choice["source"]["signature"]:
        raise ValueError("Изменились зависимости проекта. Повторите выбор проверок.")
    env = environment_path(ctx, choice)
    if env.resolve()!=env:
        raise ValueError("Проверьте путь окружения")
    python = env/("Scripts/python.exe" if os.name=="nt" else "bin/python")
    def checked(argv, timeout=300):
        result = run(folder,argv,timeout)
        if result["exit_code"] != 0:
            raise RuntimeError("Окружение проверок не готово. " + (result["error"] or result["output"])[-1200:])
        return result["output"]
    if not python.is_file():
        interpreter = ocr_runtime.installed_python(root, version) if version else sys.executable
        checked([interpreter,"-I","-m","venv",str(env)])
    if version and checked([str(python), "-I", "-S", "-c", ocr_runtime._VERSION]).strip() != version:
        raise ValueError(f"Окружение OCR не соответствует Python {version} из Dockerfile.")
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
