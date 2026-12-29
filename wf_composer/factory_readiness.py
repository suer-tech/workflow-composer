"""Read local facts only. Never fetch, call a provider or contact the OCR host."""
from contextlib import closing
from pathlib import Path
import time

from . import check_safety, factory_flow, factory_ledger, git_ops, ocr_source, projects
from .model_context import launch_roles


def describe(app,project):
    pid=project["id"]
    root=Path(project["path"])
    state=app.factory.state(pid)
    cfg,opts=state["config"],state["options"]
    phases=cfg["phases"]
    warnings=[]
    stops=[]
    git=git_ops.repo_status(root)
    base=opts["branch"] or git["branch"]
    head=None
    changes=[]
    first=[]
    excluded=[]
    ahead=behind=None
    with closing(app.store.connect()) as db:
        history=factory_ledger.history(db,pid,base)
        receipt=db.execute("""SELECT MAX(created) FROM factory_events WHERE project_id=? AND status IN
            ('accepted','supplement','ignored') AND delivery IS NOT NULL""",(pid,)).fetchone()[0]
        read=db.execute("""SELECT MAX(ended) FROM factory_checks WHERE project_id=? AND status='done'
            AND model!='Уведомление'""",(pid,)).fetchone()[0]
    try:
        factory_flow.validate_map(opts,cfg)
        if base and base in git["branches"]:
            ref="refs/heads/"+base
            head=git_ops._line(root,"rev-parse","--verify",ref)
            if opts["sequence"] and history:
                head=git_ops.next_base(root,head,history[0]["sha"])
            upstream=git_ops._line(root,"for-each-ref","--format=%(upstream)",ref).splitlines()
            if upstream and upstream[0]:
                diff=git_ops._line(root,"rev-list","--left-right","--count",head+"..."+upstream[0],codes=(0,128))
                if diff:
                    ahead,behind=map(int,diff.split())
            changes=git_ops._names(root,"status","--short","-z","--untracked-files=normal")
        elif phases["build"]["enabled"]:
            warnings.append("Подготовьте базовый коммит и выберите существующую локальную ветку.")
            if not git["head"]:
                first,excluded=git_ops.initial_files(project)
    except ValueError as exc:
        warnings.append(str(exc))
    checks=[]
    if phases["verify"]["enabled"]:
        try:
            checks=check_safety.inspect(root,cfg,projects.list_commands(app.store,pid))
            if any(not c["argv"] for c in checks):
                stops.append("Регистрация команды Verify")
            if any(c.get("dependencies") or c.get("risks") for c in checks):
                stops.append("Выбор изолированного профиля при первом запуске и после изменений")
        except (ValueError,OSError) as exc:
            warnings.append(str(exc))
    if opts["source"]=="ocr" and not state["connected"]:
        warnings.append("Локальный адаптер OCR не подключён")
    if opts["mode"]=="create":
        stops.append("Запуск каждой задачи вручную")
    if phases["enrich"]["enabled"]:
        s=phases["enrich"]["settings"]
        if s.get("briefing") and s.get("respondent")!="ai_panel":
            stops.append("Брифинг с человеком")
        from .factory_route import enabled as routing_enabled
        from .config import effective_phases
        if routing_enabled(dict(factory=True,phases=effective_phases(cfg))):
            stops.append("Enrich · "+{"manual":"согласование маршрута","guarded":"передача в разработку",
                                      "auto":"возражения судьи или неполные доказательства"}[opts["automation"]])
        elif s.get("ocr_agent"):
            stops.append("Спорный диагноз OCR и недостаточные доказательства")
    plan=phases["plan"]["settings"]
    if phases["plan"]["enabled"] and (plan.get("decomposition_mode")=="manual" or
                                      plan.get("auto_slice") and not opts["auto_slice"]):
        stops.append("Согласование Epic и Story")
    for key,p in phases.items():
        if p["enabled"] and p["gate"]["mode"] in ("human","hybrid"):
            stops.append(key+" · ручная проверка")
    if phases["approve"]["enabled"]:
        stops.append("Approve · "+("вручную" if opts["automation"]!="auto" else "при риске или неполных проверках"))
    stops.append("Внешние действия, сбой среды, конфликт Git, исчерпание лимитов")
    return dict(base=base,head=head,git=git,first=first,excluded=excluded,changes=changes,ahead=ahead,behind=behind,
        warnings=warnings,stops=stops,roles=launch_roles(cfg,app.engine.runner,project_root=root,
            ocr_notification=opts["source"]=="ocr",factory=True),checks=checks,fixes=history,receipt=receipt,
        adapter=state["connected"],read=read if opts["source"]=="ocr" else None)


def cleanup(store):
    """Retire only merged, unchanged worktrees. Never force removal, delete a branch or discard artifacts."""
    import json
    with closing(store.connect()) as db:
        rows=db.execute("""SELECT x.*,w.worktree,w.branch,p.path,s.options FROM factory_fixes x
            JOIN task_worktrees w ON w.run_id=x.run_id JOIN projects p ON p.id=x.project_id
            JOIN factory_settings s ON s.project_id=x.project_id WHERE x.integrated=1 AND x.cleaned=0
            AND json_extract(s.options,'$.retention_days')>0""").fetchall()
    for row in rows:
        days=json.loads(row["options"])["retention_days"]
        if row["created"]+days*86400>time.time():
            continue
        wt=Path(row["worktree"])
        root=Path(row["path"])
        destination=store.db_path.parent/"archive"/row["run_id"]
        try:
            if (not wt.is_dir() or wt.resolve()!=wt or wt==root or destination.exists()
                    or git_ops._line(wt,"rev-parse","HEAD")!=row["sha"]
                    or git_ops._line(wt,"symbolic-ref","HEAD")!="refs/heads/"+row["branch"]
                    or git_ops._git(root,"merge-base","--is-ancestor",row["sha"],"refs/heads/"+row["base"],codes=(0,1)).returncode):
                continue
            dirty=git_ops._names(wt,"status","--porcelain","--ignored","--untracked-files=all","-z")
            if any(not x.startswith(("?? .wf-composer/","!! .wf-composer/")) for x in dirty):
                continue
            metadata=wt/".wf-composer"
            if metadata.resolve()!=metadata:
                continue
            destination.mkdir(parents=True,exist_ok=False)
            try:
                if metadata.exists():
                    metadata.rename(destination/".wf-composer")
                git_ops._git(root,"worktree","remove",str(wt))
            except Exception:
                if wt.exists() and (destination/".wf-composer").exists() and not metadata.exists():
                    (destination/".wf-composer").rename(metadata)
                raise
            with store.transaction() as db:
                db.execute("UPDATE factory_fixes SET cleaned=1 WHERE run_id=?",(row["run_id"],))
        except (OSError,ValueError):
            continue
