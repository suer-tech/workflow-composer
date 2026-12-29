"""Isolated task worktrees, a read-only file browser and Git delivery."""
from __future__ import annotations

import hashlib
from contextlib import contextmanager, closing
import ntpath
import os
from pathlib import Path, PureWindowsPath
import subprocess
import tempfile


def _reserved(part):
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(part)
    return PureWindowsPath(part).is_reserved()  # Python 3.12


class GitDecisionRequired(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class WorkspaceChanged(ValueError):
    """The files about to be used no longer match the reviewed Git tree."""

    def __init__(self):
        super().__init__("Файлы изменились после проверки. Результаты проверок и согласования устарели.")


def _git(root, *args, data=None, codes=(0,), index=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    result = subprocess.run(
        ["git", "--literal-pathspecs", "-c", "user.name=Workflow Composer",
         "-c", "user.email=composer@localhost", "-c", "core.hooksPath=" + os.devnull,
         "-C", str(root), *args], env=env, input=data, capture_output=True,
        timeout=120, check=False,
    )
    if result.returncode not in codes:
        raise ValueError(result.stderr.decode("utf-8", "replace").strip() or "Git operation failed")
    return result


def _line(root, *args, **kwargs):
    return _git(root, *args, **kwargs).stdout.decode("utf-8", "replace").rstrip("\r\n")


def repo_initialized(path):
    root = Path(path).resolve(strict=True)
    top = _line(root, "rev-parse", "--show-toplevel", codes=(0, 128))
    if not top or Path(top).resolve() != root:
        if os.path.lexists(root / ".git"):
            raise ValueError("Invalid local .git metadata.")
        return False
    return True


def repo_status(path):
    root = Path(path).resolve(strict=True)
    if not repo_initialized(root):
        return dict(initialized=False, head=None, branch=None, branches=[])
    return dict(initialized=True,
                head=_line(root, "rev-parse", "--verify", "HEAD", codes=(0, 128)) or None,
                branch=_line(root, "symbolic-ref", "-q", "--short", "HEAD", codes=(0, 1)) or None,
                branches=_line(root, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads").splitlines())


def initialize_repo(path):
    if not repo_status(path)["initialized"]:
        _git(path, "init")
    return repo_status(path)


def _paths(store, task_id, run_id, project):
    app = Path(store.db_path).resolve().parent
    if app.is_relative_to(project):
        app = project.parent / ".wf-composer-data"
    digest = hashlib.sha256(f"{project}\0{task_id}\0{run_id}".encode()).hexdigest()[:24]
    return (app / "worktrees" / digest, f"wf/{task_id}/{digest}")


def _task(db, task_id):
    row = db.execute("SELECT t.*, p.path AS project_path, p.name, p.key, p.timezone FROM tasks t JOIN projects p "
                     "ON p.id=t.project_id WHERE t.id=?", (task_id,)).fetchone()
    if row is None:
        raise KeyError(task_id)
    return dict(row)


def _binding(db, task, run_id):
    if run_id is None:
        return {k: task[k] for k in ("worktree", "branch", "base_branch", "base_sha")} if task["worktree"] else None
    row = db.execute("SELECT worktree,branch,base_branch,base_sha FROM task_worktrees "
                     "WHERE task_id=? AND run_id=?", (task["id"], run_id)).fetchone()
    return dict(row) if row else None


def _check_binding(project, binding):
    wt = Path(binding["worktree"])
    error = GitDecisionRequired("worktree_mismatch", "Task worktree or branch changed; inspect it before continuing.")
    if not wt.is_dir() or wt.resolve() != wt:
        raise error
    parts = _line(wt, "rev-parse", "--show-toplevel", "--path-format=absolute",
                  "--git-common-dir", "HEAD", "--symbolic-full-name", "HEAD", codes=(0, 128)).splitlines()
    if len(parts) != 4 or Path(parts[0]).resolve() != wt or parts[3] != "refs/heads/" + binding["branch"]:
        raise error
    common = _line(project, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if Path(parts[1]).resolve() != Path(common).resolve():
        raise error
    head = parts[2]
    if head != binding["base_sha"] and _git(
            wt, "merge-base", "--is-ancestor", binding["base_sha"], head, codes=(0, 1)).returncode:
        raise error
    return head


def prepare_worktree(store, task_id, base_branch=None, *, init_git=False, allow_empty_commit=False, run_id=None, accepted=None):
    """Prepare a fresh run or verify the exact binding on retry."""
    key = "" if run_id is None else run_id
    with closing(store.connect()) as db:
        task = _task(db, task_id)
        project = Path(task["project_path"])
        known = _binding(db, task, key)
        if known:
            _check_binding(project, known)
            if base_branch is not None and base_branch != known["base_branch"]:
                raise GitDecisionRequired("worktree_mismatch", "This run already has a different base.")
            return known
        state = repo_status(project)
        if not state["initialized"]:
            if not init_git:
                raise GitDecisionRequired("init_git", "Initialize a Git repository before Build.")
            state = initialize_repo(project)
        if not state["head"] and not state["branches"]:
            if not allow_empty_commit:
                raise GitDecisionRequired("empty_commit", "Create an empty initial commit before Build.")
            tree = _line(project, "mktree", data=b"")
            sha = _line(project, "commit-tree", tree, "-m", "chore: initialize repository")
            _git(project, "update-ref", "HEAD", sha, "0" * len(sha))
        base = base_branch or state["branch"]
        if not base or base.startswith("-") or _git(project, "check-ref-format", "refs/heads/" + base,
                                                      codes=(0, 1)).returncode:
            raise ValueError("Select a local base branch.")
        sha = _line(project, "rev-parse", "--verify", "refs/heads/" + base + "^{commit}")
        if accepted:
            sha = next_base(project,sha,accepted)
        wt, branch = _paths(store, task_id, key, project)
        if wt.parent.resolve() != wt.parent:
            raise ValueError("Linked worktree parent is forbidden.")
        wt.parent.mkdir(parents=True, exist_ok=True)
        if wt.exists() or _git(project, "show-ref", "--verify", "--quiet", "refs/heads/" + branch,
                               codes=(0, 1)).returncode == 0:
            raise GitDecisionRequired("worktree_mismatch", "Unrecorded task branch or worktree exists; inspect it.")
        _git(project, "worktree", "add", "-b", branch, str(wt), sha)
        args = (base, sha, branch, str(wt))
        with store.transaction() as writer:
            writer.execute("INSERT INTO task_worktrees(base_branch,base_sha,branch,worktree,task_id,run_id) "
                       "VALUES(?,?,?,?,?,?)", (*args, task_id, key))
            writer.execute("UPDATE tasks SET base_branch=?,base_sha=?,branch=?,worktree=? WHERE id=?", (*args, task_id))
        return dict(base_branch=base, base_sha=sha, branch=branch, worktree=str(wt))


def _lookup(store, task_id, run_id):
    db = store.connect()
    try:
        task = _task(db, task_id)
        binding = _binding(db, task, run_id)
    finally:
        db.close()
    if binding:
        _check_binding(task["project_path"], binding)
    return task, binding


def _safe(store, wt, name):
    if not isinstance(name, str) or not name or "\\" in name or "\0" in name:
        raise ValueError("Invalid relative file path.")
    win = PureWindowsPath(name)
    if win.drive or win.root or any(p in {"", ".", ".."} or ":" in p or p.endswith((" ", "."))
                                    or p.lower() in {".git", ".wf-composer"} or
                                    _reserved(p) for p in name.split("/")):
        raise ValueError("Restricted file path.")
    target = wt / name
    resolved = target.resolve()
    database = Path(store.db_path).resolve()
    private = [database, *(Path(str(database) + s) for s in ("-wal", "-shm", "-journal"))]
    if resolved != target or resolved in private:
        raise ValueError("Linked or private file.")
    if target.is_file():
        stat = target.stat()
        if stat.st_nlink > 1:
            raise ValueError("Hard-linked files cannot be opened through the task browser.")
        for path in private:
            try:
                # SQLite sidecars can disappear as the last polling connection closes.
                private_stat = path.stat()
            except FileNotFoundError:
                continue
            if os.path.samestat(stat, private_stat):
                raise ValueError("Linked or private file.")
    return target


def _names(root, *args, index=None):
    return [os.fsdecode(p) for p in _git(root, *args, index=index).stdout.split(b"\0") if p]


def _visible(store, wt, names):
    paths = []
    for name in sorted(set(names)):
        try:
            _safe(store, wt, name)
        except (ValueError, OSError, RuntimeError):
            continue
        paths.append(name)
    return paths


def task_tree(store, task_id, *, run_id=None):
    _, binding = _lookup(store, task_id, run_id)
    if not binding:
        return {"available": False, "files": []}
    wt = Path(binding["worktree"])
    names = _names(wt, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return {"available": True, "files": [p for p in _visible(store, wt, names) if (wt / p).is_file()]}


def task_file(store, task_id, path, *, run_id=None):
    _, binding = _lookup(store, task_id, run_id)
    if not binding:
        raise ValueError("Task has no worktree.")
    wt = Path(binding["worktree"])
    target = _safe(store, wt, path)
    if not target.is_file() or path not in _names(wt, "ls-files", "-z", "--cached", "--others",
                                                  "--exclude-standard", "--", path):
        raise FileNotFoundError(path)
    return {"path": path, "content": target.read_bytes().decode("utf-8", "replace")}


@contextmanager
def _comparison(store, wt, base, *, delivery=False):
    # A user can remove an entry from the index but leave its working file in place.
    # Comparing through an index seeded with the base compares the actual working bytes.
    with tempfile.TemporaryDirectory() as temp:
        index = Path(temp) / "base-index"
        _git(wt, "read-tree", base, index=index)
        tracked = _names(wt, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                         "--name-only", "-z", base, "--", index=index)
        baseline = set(_names(wt, "ls-files", "-z", index=index))
        current = _names(wt, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        candidates = set(current) - baseline
        visible = set(_visible(store, wt, [*tracked, *candidates]))
        if delivery:
            for name in sorted((set(tracked) | candidates) - visible):
                if name.split("/")[0].lower() != ".wf-composer":
                    raise GitDecisionRequired("delivery_blocked", f"Cannot safely commit task path: {name}")
        others = {p for p in candidates & visible if (wt / p).is_file()}
        yield sorted((set(tracked) & visible) | others), others, index


def task_diff(store, task_id, path=None, *, run_id=None):
    _, binding = _lookup(store, task_id, run_id)
    if not binding:
        return dict(available=False, empty=True, base_sha=None, files=[], diff="")
    wt, base = Path(binding["worktree"]), binding["base_sha"]
    if path is not None:
        _safe(store, wt, path)
    patches = []
    with _comparison(store, wt, base) as (files, others, index):
        if path is not None:
            files = [p for p in files if p == path]
        for name in files:
            command = ["diff", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames"]
            if name in others:
                result = _git(wt, *command, "--no-index", "--", os.devnull, name, codes=(0, 1))
            else:
                result = _git(wt, *command, base, "--", name, index=index)
            patches.append(result.stdout.decode("utf-8", "replace"))
    return dict(available=True, empty=not files, base_sha=base, files=files, diff="".join(patches))


def _can_merge(root, sha, task):
    from .projects import default_scaffold

    defaults = default_scaffold(task)
    changes = _names(root, "status", "--porcelain=v1", "--untracked-files=all", "-z")
    for change in changes:
        path = change[3:]
        if not change.startswith("?? ") or path not in defaults:
            return False
        file = root / path
        if (file.resolve() != file or not file.is_file() or file.stat().st_nlink != 1
                or file.read_bytes() != defaults[path]):
            return False
        # A file, symlink or submodule at the parent would also occupy this path.
        parent_type = _line(root, "cat-file", "-t", sha + ":.wf-composer", codes=(0, 128))
        if parent_type and (parent_type != "tree" or _names(root, "ls-tree", "-z", "--name-only", sha, "--", path)):
            return False
    return True


def _merge_into(root, sha, task, expected=None):
    if expected:
        head = _line(root,"rev-parse","HEAD")
        if head == sha:
            return
        if head != expected:
            raise GitDecisionRequired("base_changed","База изменилась после проверки. Ветка сохранена. Проверьте изменения на новой базе.")
    if not _can_merge(root, sha, task):
        raise GitDecisionRequired("merge_blocked", "Destination has local changes. Commit, move or ignore untracked files before merging.")
    if expected:
        _git(root,"merge","--ff-only","--no-overwrite-ignore",sha)
        return
    if _git(root, "merge-tree", "--write-tree", "HEAD", sha, codes=(0, 1)).returncode:
        raise GitDecisionRequired("merge_conflict", "Merge conflicts with the destination branch. Task changes are preserved.")
    _git(root, "merge", "--no-edit", "--no-overwrite-ignore", sha)


def _merge(task, base, sha, expected=None):
    project = task["project_path"]
    entries = _git(project, "worktree", "list", "--porcelain", "-z").stdout.split(b"\0\0")
    for entry in entries:
        fields = entry.split(b"\0")
        if b"branch refs/heads/" + base.encode() in fields:
            root = Path(os.fsdecode(fields[0].removeprefix(b"worktree ")))
            _merge_into(root, sha, task, expected)
            return
    with tempfile.TemporaryDirectory() as temp:
        wt = Path(temp) / "destination"
        _git(project, "worktree", "add", str(wt), base)
        try:
            _merge_into(wt, sha, task, expected)
        finally:
            _git(project, "worktree", "remove", str(wt))


def _stage_snapshot(wt, index, files):
    # update-index takes exact names. A tracked file replaced by a directory
    # must be removed without recursively staging ignored files below it.
    present, removed = [], []
    gitlinks = {record.split(b"\t", 1)[1] for record in
                _git(wt, "ls-files", "--stage", "-z", index=index).stdout.split(b"\0")
                if record.startswith(b"160000 ")}
    for path in files:
        if os.fsencode(path) in gitlinks and (wt / path).is_dir():
            raise GitDecisionRequired("delivery_blocked", f"Resolve changed submodule before delivery: {path}")
        (present if (wt / path).is_file() else removed).append(os.fsencode(path))
    for names, mode in ((removed, "--force-remove"), (present, "--add")):
        if names:
            _git(wt, "update-index", mode, "-z", "--stdin",
                 data=b"\0".join(names) + b"\0", index=index)
    return _line(wt, "write-tree", index=index)


def check_run_workspace(store, task_id, run_id, workspace, *, snapshot=False):
    """Check the persisted run binding, optionally fingerprinting exactly what delivery would stage."""
    db = store.connect()
    try:
        task = _task(db, task_id)
        binding = _binding(db, task, run_id)
    finally:
        db.close()
    if not binding or Path(binding["worktree"]) != workspace:
        raise GitDecisionRequired("worktree_mismatch", "Рабочая папка запуска изменилась.")
    head = _check_binding(task["project_path"], binding)
    if head != binding["base_sha"]:
        raise GitDecisionRequired("worktree_mismatch", "HEAD запуска изменился. Проверьте ветку задачи.")
    if snapshot:
        with _comparison(store, workspace, head, delivery=True) as (files, _, index):
            return {"head": head, "tree": _stage_snapshot(workspace, index, files)}


def _commit_snapshot(wt, branch, marker, parent, tree, message):
    if _line(wt, "symbolic-ref", "-q", "HEAD", codes=(0, 1)) != "refs/heads/" + branch:
        raise GitDecisionRequired("worktree_mismatch", "Task branch changed before commit.")
    sha = _line(wt, "commit-tree", tree, "-p", parent, "-m", message)
    # The marker survives a failure to synchronize the checkout index or SQLite.
    updates = f"update refs/heads/{branch} {sha} {parent}\ncreate {marker} {sha}\n"
    _git(wt, "update-ref", "--stdin", data=updates.encode())
    return sha


def _sync_delivery_index(wt, sha):
    records = _git(wt, "diff-tree", "-r", "--raw", "--no-abbrev", "--no-renames",
                   "--no-commit-id", "-z", sha + "^", sha).stdout.split(b"\0")
    removed, updated = [], []
    for metadata, path in zip(records[::2], records[1::2]):
        _, mode, _, oid, _ = metadata.split()
        (removed if mode == b"000000" else updated).append(mode + b" " + oid + b"\t" + path + b"\0")
    changes = removed + updated
    if changes:
        _git(wt, "update-index", "-z", "--index-info", data=b"".join(changes))


def valid_subject(subject):
    header, separator, body = subject.partition(": ")
    if not separator or not body or body[0].isspace() or "\n" in subject or "\r" in subject:
        return False
    kind, bracket, scope = header.removesuffix("!").partition("(")
    if bracket and (len(scope) < 2 or not scope.endswith(")") or "(" in scope or ")" in scope[:-1]):
        return False
    return kind.isascii() and kind.isalpha() and kind.islower()


def _sensitive_name(path):
    name = path.name.casefold()
    return (name == ".env" or name.startswith((".env.", "id_rsa", "credentials", "secret"))
            or name.endswith((".pem", ".pfx", ".key")))


def finish_delivery(store, task_id, *, success, auto_commit, merge=False, message=None, run_id=None,
                    expected_snapshot=None, strict_base=False):
    if success is not True or auto_commit is not True:
        return dict(status="not_accepted" if success is not True else "disabled", commit=None, merged=False)
    subject = message or f"feat: complete {task_id}"
    if not valid_subject(subject.partition("\n")[0]):
        raise ValueError("Expected a Conventional Commit subject.")
    with store.transaction() as db:
        task = _task(db, task_id)
        binding = _binding(db, task, run_id)
        if not binding:
            return dict(status="no_worktree", commit=None, merged=False)
        head = _check_binding(task["project_path"], binding)
        wt = Path(binding["worktree"])
        row = db.execute("SELECT delivery_commit FROM task_worktrees WHERE task_id=? AND worktree=?",
                         (task_id, str(wt))).fetchone()
        marker = "refs/wf-composer/deliveries/" + binding["branch"]
        commit = row["delivery_commit"] or _line(wt, "rev-parse", "--verify", "--quiet",
                                                 marker, codes=(0, 1)) or None
        with _comparison(store, wt, head, delivery=True) as (files, _, index):
            if commit and (files or head != commit):
                raise GitDecisionRequired("worktree_mismatch", "Task changed after its delivery commit.")
            tree = _stage_snapshot(wt, index, files)
            if expected_snapshot is not None:
                # On recovery the delivery marker may precede the SQLite checkpoint.
                parent = _line(wt, "rev-parse", commit + "^") if commit else head
                if {"head": parent, "tree": tree} != expected_snapshot:
                    if commit:
                        raise GitDecisionRequired("worktree_mismatch", "Delivery commit differs from approval.")
                    raise WorkspaceChanged()
            if files:
                commit = _commit_snapshot(wt, binding["branch"], marker, head, tree, subject)
        if commit and not row["delivery_commit"]:
            _sync_delivery_index(wt, commit)
            db.execute("UPDATE task_worktrees SET delivery_commit=? WHERE task_id=? AND worktree=?",
                       (commit, task_id, str(wt)))
    merged = False
    if merge:
        # Keep the first transaction durable if the destination needs human attention.
        with store.transaction():
            _check_binding(task["project_path"], binding)
            sha = _line(wt, "rev-parse", "HEAD")
            if commit and sha != commit:
                raise GitDecisionRequired("worktree_mismatch", "Delivery commit changed before merge.")
            if sha != binding["base_sha"]:
                _merge(task, binding["base_branch"], sha, binding["base_sha"] if strict_base else None)
                merged = True
    return dict(status="committed" if commit else "empty", commit=commit, merged=merged)

def next_base(project, head, accepted):
    """Use the accepted local tip even before it is integrated into the main branch."""
    if head==accepted or not _git(project,"merge-base","--is-ancestor",accepted,head,codes=(0,1)).returncode:
        return head
    if not _git(project,"merge-base","--is-ancestor",head,accepted,codes=(0,1)).returncode:
        return accepted
    raise GitDecisionRequired("base_changed","База разошлась с последним исправлением "+accepted[:10]+
                              ". Объедините ветки и повторите запуск.")


def initial_files(project):
    from .projects import default_scaffold
    root=Path(project["path"])
    defaults=default_scaffold(project)
    candidates,excluded=[],[]
    if not repo_initialized(root):
        paths=[]
        for folder,dirs,files in os.walk(root,followlinks=False):
            dirs[:]=[d for d in dirs if d not in (".git",".wf-composer","node_modules",".venv","__pycache__")
                     and (Path(folder)/d).resolve()==(Path(folder)/d)]
            paths.extend((Path(folder)/file).relative_to(root).as_posix() for file in files)
    else:
        paths=_names(root,"ls-files","-z","--cached","--others","--exclude-standard")
    for name in sorted(set(paths)):
        path=root/name
        if name.startswith(".wf-composer/") or not path.is_file():
            continue
        if name in defaults and path.read_bytes()==defaults[name]:
            continue
        if (path.is_symlink() or not path.resolve().is_relative_to(root.resolve()) or
                _sensitive_name(path)):
            excluded.append(name)
        else:
            candidates.append(name)
    return candidates,excluded


def initial_commit(project,paths):
    root=Path(project["path"])
    if repo_status(root)["head"] or not paths or not isinstance(paths,list):
        raise ValueError("Выберите файлы для первого коммита в новом репозитории")
    available,_=initial_files(project)
    if not all(isinstance(p,str) and p in available for p in paths):
        raise ValueError("Список файлов изменился. Обновите просмотр.")
    # A private index leaves even partially staged user changes intact.
    with tempfile.TemporaryDirectory() as temp:
        index=Path(temp)/"index"
        _git(root,"add","--pathspec-from-file=-","--pathspec-file-nul",
             index=index,data=b"".join(os.fsencode(name)+b"\x00" for name in paths))
        tree=_line(root,"write-tree",index=index)
        sha=_line(root,"commit-tree",tree,"-m","chore: initialize selected project files")
        _git(root,"update-ref","HEAD",sha,"0"*len(sha))
        # Fill missing index entries only. Never replace a staged blob.
        staged=set(_names(root,"ls-files","-z"))
        for name in paths:
            if name not in staged:
                _git(root,"update-index","--add","--cacheinfo",
                     _line(root,"ls-tree",sha,"--",name).split()[0],_line(root,"rev-parse",sha+":"+name),name)
    return repo_status(root)
