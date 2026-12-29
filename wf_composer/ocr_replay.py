"""Replay a pinned OCR input on immutable Git trees, inside the approved OCR test environment."""
import json
import subprocess
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from . import check_safety, environment_setup, git_ops, ocr_source, ocr_tools, review_tools
from .model_context import model_parameters


def _materialize(root, revision, directory, dest):
    # Avoid checkout filters, project scripts, worktree files, credentials and symlinks.
    src = PurePosixPath(directory) / "src" / "ocr_platform"
    listing = git_ops._git(root, "ls-tree", "-rz", revision, "--", str(src)).stdout
    blobs = []
    for item in listing.split(b"\0"):
        if not item:
            continue
        meta, name = item.split(b"\t", 1)
        mode, kind, oid = meta.split()
        rel = PurePosixPath(name.decode()).relative_to(src)
        if (mode not in (b"100644", b"100755") or kind != b"blob" or ".." in rel.parts
                or "\\" in str(rel) or ":" in str(rel)):
            raise ValueError("Unsupported source path")
        if rel.suffix in (".py", ".json", ".yaml", ".yml", ".txt", ".j2", ".md"):
            blobs.append((oid, dest / "ocr_platform" / rel))
    if not blobs:
        raise ValueError("No OCR sources")
    data = git_ops._git(root, "cat-file", "--batch", data=b"".join(k+b"\n" for k, _ in blobs)).stdout
    pos = 0
    for oid, path in blobs:
        end = data.index(b"\n", pos)
        key, kind, size = data[pos:end].split()
        if key != oid or kind != b"blob" or not path.resolve().is_relative_to(dest.resolve()):
            raise ValueError("Invalid source blob")
        pos = end + 1
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            out.write(data[pos:pos+int(size)])
        pos += int(size) + 1


def _run(root, revision, directory, python, payload):
    with TemporaryDirectory(prefix="wf-replay-") as temp:
        dest = Path(temp)
        _materialize(root, revision, directory, dest)
        runner = Path(__file__).with_name("ocr_replay_runner.py")
        env = check_safety.environment(dest)
        env.update({k: temp for k in ("TMP", "TEMP", "TMPDIR", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA")})
        child = subprocess.run([python, "-I", "-B", "-X", "utf8", str(runner)], cwd=temp, env=env,
                               input=payload, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               timeout=180, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if child.returncode:
            raise ValueError("Offline extraction failed")
        return json.loads(child.stdout)


def compare(root, snapshot, directory, python, source, before_operation):
    # The raw trace and the extracted values never enter the journal or command logs.
    payload = json.dumps(source, ensure_ascii=False).encode()
    report = {"profile": source["profile"], "scope": "text → simple_extract_fields → profile_field_issues",
              "limitations": "Без распознавания файла, запросов к моделям, DaData, записи, очереди и доставки."}
    values = {}
    for label, revision in (("before", snapshot["head"]), ("after", snapshot["tree"])):
        before_operation()
        try:
            row = _run(root, revision, directory, python, payload)
            values[label] = row.pop("fields")
            report[label] = dict(row, revision=revision)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            report[label] = dict(revision=revision, unavailable="Не удалось выполнить обработчик в изоляции.")
    report["paired"] = len(values) == 2 and all(
        report[side].get("used") and not report[side].get("missing") for side in ("before", "after"))
    if len(values) == 2:
        old, new = values["before"], values["after"]
        report["fields"] = {
            k: ("removed" if k not in new else "added" if k not in old else
                "unchanged" if old[k] == new[k] else "filled" if old[k] is None else
                "cleared" if new[k] is None else "changed")
            for k in sorted(old.keys() | new.keys())}
    return report


def measure(ctx):
    state = ctx.state
    refs = ocr_tools.references(ctx)
    if not refs or not review_tools.access(ctx, state["phases"], analysis=True).ocr:
        return {"unavailable": "Нет привязанной обработки OCR. Используй доступные свидетельства задачи."}
    cfg = ctx.config["phases"]["verify"]
    opts = model_parameters(ctx.config, "verify", "executor", cfg.get("model") or state.get("default_model"))
    disabled = opts.get("disabled_tools", ())
    if "read" in disabled or "get_model_calls" not in ocr_tools.enabled(disabled):
        return {"unavailable": "Доступ к исходным данным отключён."}
    directory = cfg["settings"].get("directory", ".")
    if (not state.get("snapshot") or not state.get("factory", {}).get("ocr_proof")
            or "test" not in cfg["settings"]["checks"]):
        return {"unavailable": "Для автоматического повтора нужны снимок Git и изолированные тесты OCR."}
    python = environment_setup.interpreter(ctx, directory, "pytest")
    if not python:
        return {"unavailable": "Нет подготовленного изолированного окружения OCR."}
    ctx.engine.before_operation(ctx)
    try:
        row, = ocr_source._read(ctx.engine.store, ctx.task["project_id"],
                                dict(ids=[refs[0]], model_calls=True, replay=True, page=0))
        source = row["selection"]
        if row["id"] != refs[0] or not source["text"] or not source["calls"]:
            raise ValueError("Missing input")
        if row["profile"] not in ("rtk2", "rtk3"):
            return {"unavailable": "Для этого профиля нет адаптера локального повтора."}
        source["profile"] = row["profile"]
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        return {"unavailable": "Исходный текст или сохранённые вызовы OCR недоступны."}
    return compare(ctx.workspace, state["snapshot"], directory, python, source,
                   lambda: ctx.engine.before_operation(ctx))
