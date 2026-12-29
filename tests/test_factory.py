from contextlib import closing
import json
from pathlib import Path
from threading import Event
import time

import pytest

from wf_composer import ocr_source, projects
from wf_composer.config import factory_preset
from wf_composer.factory import DEFAULTS
from wf_composer.server import create_server


@pytest.fixture
def local(tmp_path):
    with create_server(tmp_path/"data", port=0) as server:
        app = server.app
        pid = projects.open_project(app.store, tmp_path/"project")["id"]
        yield app, pid


def wait(factory, pid):
    for _ in range(300):
        with factory.lock:
            if pid not in factory.workers:
                return factory.state(pid)
        time.sleep(.02)
    pytest.fail("Check did not finish")


def answer(*keys, runs=()):
    return dict(status="ok", input_tokens=120, output_tokens=70, text=json.dumps({
        "summary":"Проверена обработка", "findings":[dict(status="confirmed",key=k,title="Проверить "+k,
            evidence="Обязательство пропущено",cause="Шаблон",acceptance="16 и 17",runs=runs) for k in keys]}))


def test_intake_marks_each_active_source(local):
    app,pid=local
    app.factory.save(pid,{"options":dict(DEFAULTS,notifications=True)})
    with app.store.transaction() as db:
        db.execute("INSERT INTO factory_checks(project_id,status) VALUES(?, 'running')",(pid,))
    assert app.factory.phase(pid)["active_steps"]==["schedule"]
    with app.store.transaction() as db:
        db.execute("INSERT INTO factory_checks(project_id,status) VALUES(?, 'inbox')",(pid,))
    assert app.factory.phase(pid)["active_steps"]==["notifications","schedule"]


def test_factory_metadata_is_portable_and_cannot_overwrite_existing(local):
    app,pid=local
    with pytest.raises(ValueError,match="название"):
        app.factory.save(pid,dict(create_only=True,options={"name":"  "}))
    options=dict(name="OCR",description="Поля документов\nПроверка валидатора",intake="single")
    app.factory.save(pid,dict(create_only=True,options=options))
    with pytest.raises(ValueError,match="уже создана"):
        app.factory.save(pid,dict(create_only=True,options={"name":"Другая"}))
    assert app.factory.state(pid)["checks"]==[]
    template=app.factory.export(pid)
    other=projects.open_project(app.store,app.store.db_path.parent/"another")["id"]
    app.factory.save(other,template,importing=True)
    for project in (pid,other):
        saved=app.factory.state(project)["options"]
        assert saved["name"]==options["name"] and saved["description"]==options["description"]


def test_project_map_and_portable_profile(local):
    app,pid=local
    other=projects.open_project(app.store,app.store.db_path.parent/"another")["id"]
    def create(pid):
        return app.route(["projects",pid,"tasks"],{},{"prompt":"New"},True)["id"]
    before=create(pid)
    template=json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_text("utf8"))
    template["options"]["enabled"]=True
    result=app.factory.save(pid,template,importing=True)
    assert result["options"]["enabled"] and not result["next_at"]
    assert app.factory.phase(pid)["status"]=="idle"
    after=create(pid)
    assert app.workflow(before)==app.workflow(create(other))==factory_preset("fast")
    assert app.workflow(after)==template["config"]
    exported=app.factory.export(pid)
    assert "ssh" not in exported and "checks" not in exported and "tasks" not in exported
    assert exported["prompts"]["build"]["executor"]==template["prompts"]["build"]["executor"]
    app.factory.save(other,exported,importing=True)
    assert app.factory.export(other)==exported
    app.settings.save_project_workflow(pid,factory_preset("review"))
    assert app.workflow(after)==template["config"]
    assert app.workflow(create(pid))==factory_preset("review")
    exported["prompts"]["review"]["invalid"] = "broken"
    with pytest.raises(ValueError):
        app.factory.save(pid,exported,importing=True)
    assert app.settings.project_workflow(pid)==factory_preset("review")


def test_schedule_repeats_do_not_duplicate_or_launch_unconfirmed(local):
    app,pid=local
    calls=[]
    def runner(**kw):
        calls.append(kw)
        return answer("same","SAME")
    app.engine.runner=runner
    factory=app.factory
    factory.save(pid,dict(options=DEFAULTS | dict(enabled=True,interval=2)))
    factory.tick()
    assert not calls and not factory.state(pid)["next_at"]
    factory.control(pid,dict(action="start"))
    due=factory.state(pid)["next_at"]
    assert due and due<=time.time()
    assert factory.control(pid,dict(action="start"))["next_at"]==due
    factory.tick()
    state=wait(factory,pid)
    assert state["next_at"]>time.time() and len(state["tasks"])==1
    assert not calls[0]["writable"] and state["tasks"][0]["state"]=="created"
    factory.submit(pid)
    assert len(wait(factory,pid)["tasks"])==1
    app.engine.runner=lambda **kw:dict(status="ok", text="unstructured")
    factory.submit(pid)
    assert wait(factory,pid)["checks"][0]["status"]=="error"
    app.engine.runner=lambda **kw:answer()
    factory.submit(pid)
    assert len(wait(factory,pid)["tasks"])==1


def test_read_only_server_cursor_manual_alert_validation(local,monkeypatch):
    app,pid=local
    uid="00000000-0000-4000-8000-000000000001"
    history=[]
    def collect(store,project,args):
        history.append(args)
        return [dict(id=uid,finished="2026-01-02T03:04:05",text="password=abc123 Поле 7",events=[])]
    monkeypatch.setattr(ocr_source,"_read",collect)
    monkeypatch.setattr(ocr_source,"connected",lambda *a:True)
    app.factory.save(pid,{"options":DEFAULTS | dict(source="ocr",enabled=True)})
    app.factory.control(pid,dict(action="start"))
    app.engine.runner=lambda **kw:answer("validator",runs=["fake"])
    app.factory.submit(pid)
    assert wait(app.factory,pid)["checks"][0]["status"]=="error"
    def review(**kw):
        assert "abc123" not in kw["prompt"] and "Поле 7" in kw["prompt"]
        return answer("validator",runs=[uid])
    app.engine.runner=review
    with pytest.raises(ValueError,match="выключен"):
        app.factory.submit(pid,"pipeline_run_id: "+uid)
    for msg in ("","") :
        app.factory.submit(pid,msg)
        state=wait(app.factory,pid)
        assert state["checks"][0]["status"]=="done"
    assert history[1]["ids"]==[] and history[1]["cursor"] is None
    assert history[2]["cursor"]==["2026-01-02T03:04:05",uid]
    assert len(state["tasks"])==1 and "Поле 7" not in json.dumps(state,ensure_ascii=False)
    assert uid in projects.get_task(app.store,state["tasks"][0]["task_id"])["prompt"]


def test_auto_launch_real_engine_in_project_order(local):
    app,pid=local
    factory=app.factory
    app.settings.save_project_workflow(pid,factory_preset("review"))
    factory.save(pid,{"options":DEFAULTS | dict(mode="launch",enabled=True)})
    factory.control(pid,dict(action="start"))
    def runner(**kw):
        if "этап мониторинга" in kw["prompt"]:
            return answer("abc","def")
        return dict(status="ok",text='{"verdict":"pass","feedback":"ok","findings":false}',input_tokens=1,output_tokens=1)
    app.engine.runner=runner
    app.engine._launch=lambda run_id:None
    for count in (1,1,2):
        factory.submit(pid)
        state=wait(factory,pid)
        assert state["checks"][0]["status"]=="done"
        with closing(app.store.connect()) as db:
            rows=db.execute("SELECT * FROM runs").fetchall()
        assert len(rows)==count
        if count==1 and len(state["checks"])==2:
            with app.store.transaction() as db:
                db.execute("UPDATE runs SET status='done'")
    assert len(state["tasks"])==2 and all(t["run_id"] for t in state["tasks"])


def test_disable_during_check_cancels_creation(local):
    app,pid=local
    entered,go=Event(),Event()
    def runner(**kw):
        entered.set()
        go.wait(3)
        return answer("late")
    app.engine.runner=runner
    app.factory.save(pid,dict(options={"enabled":True}))
    app.factory.control(pid,dict(action="start"))
    app.factory.submit(pid)
    assert entered.wait(2)
    with pytest.raises(ValueError):
        app.factory.submit(pid)
    app.factory.save(pid,dict(options={"enabled":False}))
    go.set()
    state=wait(app.factory,pid)
    assert not state["tasks"] and state["next_at"] is None
    assert state["checks"][0]["status"]=="error"


UID="00000000-0000-4000-8000-000000000033"


def alerts(app,pid,mode="create"):
    profile=json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_text("utf8"))
    profile["options"].update(mode=mode,intake="continuous")
    for name,p in profile["config"]["phases"].items():
        p["enabled"]=name=="enrich"
    enrich=profile["config"]["phases"]["enrich"]
    enrich["settings"].update(ocr_model="pi/test/checker",code_research=False)
    enrich["model_options"]={"executor":{"session":"fresh"}}
    enrich["gate"]["mode"]="off"
    result=app.factory.save(pid,profile,importing=True)
    app.factory.control(pid,dict(action="start"))
    return result


@pytest.mark.parametrize("verdict",["confirmed","uncertain","no_defect"])
def test_alert_defers_server_and_model_until_enrich(local,monkeypatch,verdict):
    app,pid=local
    alerts(app,pid)
    history=[]
    def read(store,project,args):
        history.append(args)
        return [dict(id=UID,finished="2026-01-02T03:04:05",text="private-source password=secret123")]
    monkeypatch.setattr(ocr_source,"_read",read)
    calls=[]
    def runner(**kw):
        calls.append(kw)
        return dict(status="ok",text=json.dumps(dict(verdict=verdict,summary="Synthetic diagnosis")))
    app.engine.runner=runner
    with pytest.raises(ValueError,match="pipeline_run_id"):
        app.factory.notify(pid,"No ID")
    for msg in ("pipeline_run_id: "+UID+" password=hidden123","/trace "+UID):
        app.route(["projects",pid,"factory-notify"],{},dict(notification=msg),True)
    state=app.factory.state(pid)
    assert not calls and not history and len(state["tasks"])==1
    task=state["tasks"][0]["task_id"]
    assert "hidden123" not in projects.get_task(app.store,task)["prompt"]
    run=app.engine.start(task,app.workflow(task))
    for _ in range(250):
        state=app.engine.state(run)
        if state["status"]!="running":
            break
        time.sleep(.02)
    assert len(history)==1 and history[0]["ids"]==[UID],str(state)[:800]
    assert len(calls)==1 and calls[0]["model"]=="pi/test/checker"
    assert not calls[0]["writable"] and "private-source" in calls[0]["prompt"] and "secret123" not in calls[0]["prompt"]
    with closing(app.store.connect()) as db:
        events=list(db.execute("SELECT payload FROM events WHERE run_id=?", (run,)))
        assert all("private-source" not in e[0] for e in events)
    if verdict=="confirmed":
        assert state["status"]=="done",str(state)[:800]
    else:
        assert state["decision"]["kind"]=="ocr_decision",str(state)[:800]
        d=state["decision"]
        app.engine.decide(run,d["decision_id"],d["revision"],"accept")
        for _ in range(250):
            if app.engine.state(run)["status"]!="running":
                break
            time.sleep(.02)
        assert len(history)==len(calls)==1


def test_alert_while_polling_does_not_duplicate(local,monkeypatch):
    app,pid=local
    state=alerts(app,pid)
    monkeypatch.setattr(ocr_source,"connected",lambda *a:True)
    app.factory.save(pid,dict(options=state["options"]|dict(enabled=True)))
    app.factory.control(pid,dict(action="start"))
    monkeypatch.setattr(ocr_source,"_read",lambda *a:[dict(id=UID,finished="2026-01-02T03:04:05")])
    entered,go=Event(),Event()
    def runner(**kw):
        entered.set()
        go.wait(3)
        return answer("validator",runs=[UID])
    app.engine.runner=runner
    app.factory.submit(pid)
    assert entered.wait(2)
    app.factory.notify(pid,"/trace "+UID)
    assert len(app.factory.state(pid)["tasks"])==1
    go.set()
    wait(app.factory,pid)
    app.factory.tick()
    state=app.factory.state(pid)
    assert state["next_at"] and len(state["tasks"])==1
    assert "Повторов · 1" in state["checks"][1]["detail"]


def test_adapter_offline(local,monkeypatch,tmp_path):
    import base64, zlib, shutil
    if not shutil.which("pwsh"):
        pytest.skip("PowerShell 7 required")
    app,pid=local
    monkeypatch.setattr(ocr_source,"_folder",lambda *a:tmp_path/"bound")
    compile(ocr_source._READER,"remote","exec")
    data=base64.b64encode(zlib.compress(json.dumps([{"id":UID}]).encode())).decode()
    source=tmp_path/"fake.ps1"
    source.write_text("function Invoke-OcrSsh {param([string]$Script)\n"
                      "if ($Script -notmatch 'default_transaction_read_only=on' -or $Script -match 'inject') {throw 'bad'}\n"
                      "'OCR_DATA="+data+"'\n'REMOTE_EXIT=0'\n}")
    ocr_source.bind(app.store,pid,source)
    assert ocr_source.collect(app.store,{"id":pid},dict(interval=3,limit=1),None,"/trace "+UID+"\ninject")==[{"id":UID}]
    (tmp_path/"bound"/"reader.ps1").write_text("changed")
    assert not ocr_source.connected(app.store,pid)


def test_local_alert_bridge_and_scoped_checks(tmp_path):
    from wf_composer.check_detection import discover
    from threading import Thread
    with create_server(tmp_path/"data", port=0) as server:
        app=server.app
        project=tmp_path/"project"
        pid=projects.open_project(app.store,project)["id"]
        alerts(app,pid)
        worker=Thread(target=server.serve_forever)
        worker.start()
        try:
            for label in ("one","two"):
                check=ocr_source.forward(server.server_port,pid,json.dumps(dict(pipeline_run_id=UID,notice=label)))
                assert check
        finally:
            server.shutdown()
            worker.join()
        task,=projects.list_tasks(app.store,pid)
        assert "one" in task["prompt"] and "two" in task["prompt"]
        for name in ("NLP","OCR-document-parser"):
            target=project/name
            (target/"tests").mkdir(parents=True)
            (target/"pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths=["tests"]\n[tool.ruff]\n')
            (target/"tests/test_sample.py").write_text("def test_ok(): pass")
        for purpose in ("lint","test"):
            found,=discover(project,purpose,"python",directory="OCR-document-parser")
            assert found["cwd"]=="OCR-document-parser"
            with pytest.raises(ValueError):
                discover(project,purpose,"python",directory="../data")


def test_notification_preview_and_automatic_intake(local,monkeypatch):
    app,pid=local
    opts=alerts(app,pid,mode="launch")["options"]
    app.engine._launch=lambda rid: None
    def preview(message):
        return app.route(["projects",pid,"factory-preview"],{},dict(options=opts,notification=message),True)
    message="#OCR0001 Не заполнено обязательное поле\n/trace "+UID
    result=preview(message)
    assert result["action"]=="launch"
    assert "#OCR0001 OCR · Заполнение полей · 00000000" in result["tasks"][0]["prompt"]
    for text in (message, "Другое событие /trace "+UID):
        context=app.factory.context(pid,dict(options=opts,channel="notification",notification=text))
        handoff=context["tasks"][0]["prompt"]
        assert "Уведомление может быть ложным" in handoff and text in handoff
        assert "Исправляй" not in handoff and opts["instructions"] not in handoff
        assert handoff in context["enrich"] and "no_defect" in context["enrich"]
        assert "ложным или ожидаемым" in context["enrich"]
    assert not app.factory.state(pid)["checks"] and not projects.list_tasks(app.store,pid)
    opts["unmatched"]="ignore"
    opts["rules"][1]["action"]="create"
    app.factory.save(pid,dict(options=opts))
    app.factory.notify(pid,"Плановая сводка")
    assert not app.factory.state(pid)["tasks"]
    app.factory.notify(pid,message)
    task,=app.factory.state(pid)["tasks"]
    assert task["run_id"] and task["state"]=="started"
    assert projects.get_task(app.store,task["task_id"])["prompt"]==result["tasks"][0]["prompt"]
    assert app.engine.state(task["run_id"])["phase"]=="enrich"
    app.factory.notify(pid,"Ревью OCR\n/trace "+UID[:-1]+"4")
    assert app.factory.state(pid)["tasks"][0]["state"]=="created"
    app.factory.save(pid,dict(options=opts|dict(phase_enabled=False)))
    assert not app.factory.phase(pid)["notifications"]
    with pytest.raises(ValueError,match="выключен"):
        app.factory.notify(pid,message)


def test_generic_text_uses_project_rules_without_ocr(local):
    app,pid=local
    options=dict(source="project",notifications=True,unmatched="ignore",
                 rules=[dict(match="Build failed\nошибка сборки",action="inherit",title="CI",instructions="Проверь сборку")])
    app.factory.save(pid,dict(options=options))
    app.factory.control(pid,dict(action="start"))
    for msg in ("Отчёт","BUILD FAILED #123","BUILD FAILED #123"):
        app.factory.notify(pid,msg)
    task,=projects.list_tasks(app.store,pid)
    assert task["prompt"].startswith("CI\n\nПроверь сборку")
    assert "pipeline_run_id" not in task["prompt"]


def setup_factory_repository(app, pid):
    import subprocess
    path = projects.get_project(app.store, pid)["path"]
    subprocess.run(["git","init","-b","main"],cwd=path,check=True)
    subprocess.run(["git","-c","user.name=Test","-c","user.email=test@example.com",
                    "commit","--allow-empty","-m","fixture"],cwd=path,check=True)


def test_single_waits_for_external_input_and_stops_after_first_task(local):
    app,pid=local
    setup_factory_repository(app,pid)
    profile=json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_text("utf8"))
    app.factory.save(pid,profile,importing=True)
    app.engine._launch=lambda rid:None
    msg="/trace "+UID
    assert app.factory.phase(pid)["status"]=="idle"
    with pytest.raises(ValueError,match="закрыт"):
        app.factory.notify(pid,msg)
    assert app.factory.control(pid,{"action":"start"})["runtime"]["status"]=="open"
    with pytest.raises(ValueError,match="Мониторинг выключен"):
        app.factory.submit(pid)
    with pytest.raises(ValueError,match="один ID"):
        app.factory.notify(pid,msg+"\n/trace "+UID[:-1]+"2")
    assert not app.factory.state(pid)["checks"]
    def deliver(text):
        return app.route(["projects",pid,"factory-notify"],{},{"notification":text},True)
    deliver(msg)
    a,=app.factory.board(pid)["tasks"]
    assert a["status"]=="running" and a["version"]==1 and a["notice"]
    assert app.factory.phase(pid)["status"]=="closed"
    with pytest.raises(ValueError,match="закрыт"):
        deliver(msg[:-1]+"4")
    app.factory.control(pid,{"action":"start"})
    deliver(msg)
    assert app.factory.phase(pid)["status"]=="open"
    deliver(msg[:-1]+"4")
    board=app.factory.board(pid)
    assert board["runtime"]["status"]=="closed" and not board["next_at"]
    assert [t["status"] for t in board["tasks"]]==["running","queued"]
    key=board["tasks"][-1]["id"]
    with pytest.raises(ValueError,match="заняты"):
        app.engine.start(key,app.workflow(key))


def test_batch_pause_capacity_and_parallel_limits(local):
    app,pid=local
    factory=app.factory
    app.engine._launch=lambda rid:None
    opts=dict(intake="batch",notifications=True,mode="launch",batch_size=2,queue_limit=2,parallel=2)
    app.settings.save_project_workflow(pid,factory_preset("review"))
    factory.save(pid,dict(options=opts))
    factory.control(pid,dict(action="start"))
    factory.control(pid,dict(action="pause_queue"))
    factory.notify(pid,"first")
    factory.notify(pid,"second")
    assert factory.phase(pid)["status"]=="filled"
    with pytest.raises(ValueError,match="закрыт"):
        factory.notify(pid,"third")
    factory.control(pid,dict(action="next"))
    assert factory.phase(pid)["status"]=="full"
    with pytest.raises(ValueError,match="очереди"):
        factory.notify(pid,"third")
    factory.control(pid,dict(action="pause"))
    factory.tick()
    assert [t["status"] for t in factory.board(pid)["tasks"]]==["queued","queued"]
    factory.control(pid,dict(action="resume_queue"))
    factory.tick()
    factory.tick()
    assert factory.board(pid)["occupied"]==2
    factory.control(pid,dict(action="resume"))
    factory.notify(pid,"third")
    assert [t["status"] for t in factory.board(pid)["tasks"]]==["running","running","queued"]
    factory.save(pid,dict(options=opts|dict(notifications=False,phase_enabled=False)))
    with app.store.transaction() as db:
        db.execute("UPDATE runs SET status='done' WHERE project_id=?", (pid,))
    factory.tick()
    assert [t["status"] for t in factory.board(pid)["tasks"]]==["done","done","running"]


def test_new_map_switch_does_not_version_an_unchanged_factory(local):
    app, pid = local
    app.factory.save(pid, dict(options=dict(notifications=True)))
    with app.store.transaction() as db:
        db.execute("""UPDATE factory_versions SET config=json_remove(config,'$.phases.verify.settings.update_map')
                      WHERE project_id=?""", (pid,))
    cfg = app.settings.project_workflow(pid)
    app.settings.save_project_workflow(pid, cfg)
    assert len(app.factory.board(pid)["versions"]) == 1
    cfg["phases"]["verify"]["settings"]["update_map"] = True
    app.settings.save_project_workflow(pid, cfg)
    assert len(app.factory.board(pid)["versions"]) == 2


def test_factory_immutable_versions_apply_and_restore(local):
    app,pid=local
    f=app.factory
    app.engine._launch=lambda rid:None
    app.settings.save_project_workflow(pid,factory_preset("review"))
    f.save(pid,dict(options=dict(notifications=True)))
    f.control(pid,dict(action="start"))
    original=app.settings.prompt_snapshot(pid,include_defaults=True)
    f.notify(pid,"a")
    f.notify(pid,"b")
    first,second=f.board(pid)["tasks"]
    app.settings.save_prompt(pid,"review","executor","New instruction")
    app.settings.save_project_workflow(pid,factory_preset("fast"))
    run=app.engine.start(first["id"],app.workflow(first["id"]))
    with closing(app.store.connect()) as db:
        frozen=json.loads(db.execute("SELECT state_json FROM runs WHERE run_id=?", (run,)).fetchone()[0])
    assert frozen["prompts"]==original
    version=f.board(pid)["versions"][0]["version"]
    assert version==3
    changed=f.control(pid,dict(action="apply",version=version))
    assert [t["version"] for t in changed["tasks"]]==[1,3]
    assert app.workflow(second["id"])==factory_preset("fast")
    f.control(pid,dict(action="restore",version=1))
    assert app.settings.prompt_snapshot(pid,include_defaults=True)==original
    assert app.settings.project_workflow(pid)==factory_preset("review")
    assert app.workflow(second["id"])==factory_preset("fast")
    f.notify(pid,"c")
    assert f.board(pid)["tasks"][-1]["version"]==4
    with pytest.raises(ValueError):
        f.control(pid,dict(action="apply",version=3))


def test_monitoring_pause_does_not_drop_inflight_check(local):
    app,pid=local
    f=app.factory
    f.save(pid,{"options":dict(intake="batch",batch_size=1,enabled=True)})
    f.control(pid,dict(action="start"))
    started,release=Event(),Event()
    def runner(**kw):
        started.set()
        release.wait(5)
        return answer("a")
    app.engine.runner=runner
    f.submit(pid)
    assert started.wait(5)
    try:
        f.control(pid,{"action":"pause"})
    finally:
        release.set()
    state=wait(f,pid)
    assert len(state["tasks"])==1 and state["next_at"] is None
    f.control(pid,{"action":"resume"})
    assert f.phase(pid)["status"]=="filled"
    assert f.phase(pid)["next_at"] is None
    assert f.control(pid,{"action":"next"})["next_at"]


def test_board_outcomes_include_more_than_the_archive_page(local):
    from datetime import datetime, timedelta
    app, pid = local
    today = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
    with app.store.transaction() as db:
        rows = [("done", 0)] * 51 + [("cancelled", 1), ("stopped", 6), ("done", 7)]
        for i, (status, age) in enumerate(rows):
            task = projects.insert_task(db, pid, f"Task {i}")
            check = db.execute("INSERT INTO factory_checks(project_id,started) VALUES(?,?)",
                               (pid, (today - timedelta(days=age)).timestamp())).lastrowid
            db.execute("INSERT INTO factory_tasks(project_id,task_id,check_id,state,fingerprint) VALUES(?,?,?,?,?)",
                       (pid, task["id"], check, status, str(i)))
    board = app.factory.board(pid)
    days = board["outcomes"]
    assert len(board["tasks"]) == 50 and len(days) == 7
    assert days[-1]["done"] == board["today"] == 51
    assert days[-2]["cancelled"] == days[0]["stopped"] == 1
    assert sum(day["done"] for day in days) == 51


def test_board_outcomes_use_last_run_and_separate_integration(local):
    from datetime import datetime, timedelta, timezone
    app, pid = local
    end = datetime.now(timezone.utc)
    with app.store.transaction() as db:
        for i, duration in enumerate((60, 120, 600)):
            task = projects.insert_task(db, pid, f"Task {i}")["id"]
            check = db.execute("INSERT INTO factory_checks(project_id,started) VALUES(?,?)",
                               (pid, end.timestamp())).lastrowid
            db.execute("INSERT INTO factory_tasks(project_id,task_id,check_id,state,fingerprint) VALUES(?,?,?,?,?)",
                       (pid, task, check, "created", task))
            for attempt, seconds in enumerate((900, duration)):
                rid = f"run-{i}-{attempt}"
                db.execute("""INSERT INTO runs(run_id,task_id,project_id,workspace,status,revision,
                            config_json,state_json,created_at,updated_at) VALUES(?,?,?,'.','done',1,'{}','{}',?,?)""",
                           (rid, task, pid, (end - timedelta(seconds=seconds)).isoformat(), end.isoformat()))
                if attempt == 0 or i != 2:
                    db.execute("INSERT INTO factory_fixes(project_id,task_id,run_id,sha,integrated) VALUES(?,?,?,?,?)",
                               (pid, task, rid, "ab1234", i == 0))
    days = app.factory.board(pid)["outcomes"]
    day, = [d for d in days if d["timed"]]
    assert day["done"] == day["timed"] == 3
    assert day["median"] == 120 and day["p90"] == 600
    assert day["committed"] == 2 and day["integrated"] == 1
    assert all(d["median"] is None and d["p90"] is None for d in days if not d["timed"])


def test_board_decisions_and_applied_judge_returns(local):
    from datetime import datetime, timezone
    app, pid = local
    end = datetime.now(timezone.utc)
    with app.store.transaction() as db:
        for i, (decision, route) in enumerate([
            ("observe", "model_error"), ("develop", "local"), ("close_case", "already_fixed"),
            ("close_case", "normal"), ("inconclusive", "investigate"), ("diagnostics", "diagnostics"),
        ]):
            task = projects.insert_task(db, pid, f"Task {i}")["id"]
            check = db.execute("INSERT INTO factory_checks(project_id,started) VALUES(?,?)",
                               (pid, end.timestamp())).lastrowid
            db.execute("INSERT INTO factory_tasks(project_id,task_id,check_id,state,fingerprint) VALUES(?,?,?,?,?)",
                       (pid, task, check, "created", task))
            rid = f"result-{i}"
            reject = dict(reviewer="judge", verdict="reject")
            results = [
                dict(attempt_id="one", reviews=[reject, reject]),
                dict(attempt_id="two", reviews=[dict(reviewer="human", verdict="reject")]),
                dict(attempt_id="three", reviews=[dict(reject, stage="ocr_gate")]),
                dict(attempt_id="unused", reviews=[reject]),
                dict(phase="build", outcome="accepted", result=dict(changed_paths=["source.py"])),
            ] if i == 1 else []
            db.execute("""INSERT INTO runs(run_id,task_id,project_id,workspace,status,revision,
                        config_json,state_json,created_at,updated_at) VALUES(?,?,?,'.','done',1,'{}',?,?,?)""",
                       (rid, task, pid, json.dumps(dict(results=results)), end.isoformat(), end.isoformat()))
            db.execute("""INSERT INTO factory_observations(project_id,run_id,case_key,route,outcome,signals)
                          VALUES(?,?,?,?,?,'{}')""", (pid, rid, task, route, decision))
            if i == 1:
                for kind, data in [
                    ("ocr_revision", dict(reviewer="judge")), ("route_research", dict(decided_by="agent")),
                    ("route_research", dict(decided_by="human")),
                    ("phase_rejected", dict(attempt_id="one")), ("transition", {}),
                    ("phase_rejected", dict(attempt_id="two")), ("transition", {}),
                    ("phase_rejected", dict(attempt_id="three")), ("transition", {}),
                    ("phase_rejected", dict(attempt_id="unused")),
                ]:
                    db.execute("INSERT INTO events(run_id,task_id,kind,payload,created_at) VALUES(?,?,?,?,?)",
                               (rid, task, kind, json.dumps(data), end.isoformat()))
    day = app.factory.board(pid)["outcomes"][-1]
    assert day["decisions"] == dict(changed=1, observe=1, already_fixed=1, close_case=1, inconclusive=1, diagnostics=1)
    assert sorted(day["judge_returns"]) == [0, 0, 0, 0, 0, 3]


def test_board_incremental_refresh_and_single_save(local):
    app,pid=local
    factory=app.factory
    factory.save(pid,{"options":dict(notifications=True)})
    factory.control(pid,dict(action="start"))
    first=factory.board(pid)
    assert factory.board(pid,first["stamp"])=={"unchanged":True}
    old_stamp = first["stamp"].rsplit("-", 1)[-1]
    refreshed = factory.board(pid, old_stamp, delta=True)
    assert not refreshed["delta"] and len(refreshed["outcomes"]) == 7
    stale = factory.board(pid, "v2-2000-01-01-" + old_stamp, delta=True)
    assert stale["outcomes"] == first["outcomes"] and not stale["delta"]
    result=app.route(["projects",pid,"workflow"],{},dict(config=factory_preset("review"),
        prompts=[dict(phase="review",role="executor",text="custom")]),True)
    assert result["records"][0]["text"]=="custom"
    second=factory.board(pid,first["stamp"])
    assert second["versions"][0]["version"]==2
    factory.notify(pid,"Check")
    updated=factory.board(pid,second["stamp"],delta=True)
    assert updated["delta"] and len(updated["outcomes"]) == 7
    assert updated["tasks"][0]["version"]==2
    assert updated["tasks"][0]["status"]=="created"
    assert factory.board(pid,updated["stamp"])=={"unchanged":True}

def test_start_requires_channel_and_explicit_reactivation(local):
    app,pid=local
    f=app.factory
    f.save(pid,dict(options={}))
    with pytest.raises(ValueError,match="Включите"):
        f.control(pid,{"action":"start"})
    opts=dict(intake="single",notifications=True)
    f.save(pid,dict(options=opts))
    f.control(pid,{"action":"start"})
    f.save(pid,dict(options=opts|dict(enabled=True)))
    assert not f.phase(pid)["receiving"] and not f.phase(pid)["next_at"]
    f.tick()
    assert not f.state(pid)["checks"]
    app.engine.runner=lambda **kw:answer("issue")
    f.control(pid,{"action":"start"})
    f.tick()
    state=wait(f,pid)
    assert len(state["tasks"])==1 and not state["next_at"]
    with pytest.raises(ValueError,match="закрыт"):
        f.notify(pid,"secondary")
    assert f.phase(pid)["status"]=="closed"

def test_single_shares_one_slot_between_inflight_poll_and_notification(local):
    app,pid=local
    f=app.factory
    f.save(pid,{"options":dict(intake="single",notifications=True,enabled=True)})
    started,release=Event(),Event()
    def runner(**kw):
        started.set()
        release.wait(5)
        return answer("second")
    app.engine.runner=runner
    f.control(pid,{"action":"start"})
    f.tick()
    assert started.wait(3)
    try:
        f.notify(pid,"first")
        with pytest.raises(ValueError,match="Дождитесь"):
            f.control(pid,{"action":"start"})
    finally:
        release.set()
    state=wait(f,pid)
    assert len(state["tasks"])==1 and not state["next_at"]
    assert all(c["status"]=="done" for c in state["checks"])
    assert f.phase(pid)["status"]=="closed"


def test_reopen_preserves_explicit_start_but_import_waits(tmp_path):
    with create_server(tmp_path/"data",port=0) as server:
        app=server.app
        pid=projects.open_project(app.store,tmp_path/"project")["id"]
        app.factory.save(pid,{"options":dict(intake="single",notifications=True)})
        app.factory.control(pid,{"action":"start"})
    with create_server(tmp_path/"data",port=0) as server:
        f=server.app.factory
        assert f.phase(pid)["receiving"]
        f.save(pid,f.export(pid),importing=True)
        assert not f.phase(pid)["receiving"]
        with pytest.raises(ValueError,match="закрыт"):
            f.notify(pid,"early")

def test_ocr_tools_scope_cache_and_limits(monkeypatch):
    from wf_composer.ocr_tools import Investigation, NAMES
    from wf_composer.pi_runner import pi_tools
    assert set(NAMES).isdisjoint(pi_tools(False,False,[]))
    assert set(NAMES).isdisjoint(pi_tools(True,False,[]))
    assert set(NAMES).intersection(pi_tools(True,False,[],ocr=True)) == {"get_model_calls"}
    assert set(NAMES).isdisjoint(pi_tools(True,False,[],disabled=("get_model_calls",),ocr=True))
    assert set(NAMES)<=set(pi_tools(False,False,[],ocr=True))
    calls=[]
    second=UID[:-1]+"5"
    run=dict(id=UID,profile="p",fields={"a":1},status="ok",text="source",retries=1,events=[
        dict(step="fields",attempt=1),dict(step="validation_result",attempt=2,detail={"issues":["rule"]})])
    def read(store,pid,args):
        calls.append(args)
        assert pid=="project"
        if args.get("similar"):
            return [dict(id=second,profile="p",status="ok",text="excluded"),
                    dict(id=UID[:-1]+"6",profile="other")]
        return [dict(run,id=args["ids"][0],text="sample password=testsecret",fields={"token":"bad"})]
    monkeypatch.setattr(ocr_source,"_read",read)
    reader=Investigation(None,"project",run)
    assert reader("get_processing",{})["fields"]=={"a":1}
    assert reader("get_document",{})["text"]=="source"
    assert reader("get_validation",{})["events"]==run["events"][1:]
    assert reader("get_attempts",{})["events"][1]["attempt"]==2
    assert reader("get_trace",{})["events"]==run["events"]
    for args in ({"ref":1},{"ref":True},{"cmd":"whoami"},{"ref":-1}):
        assert "error" in reader("get_document",args)
    assert not calls
    matches=reader("find_similar",{})["runs"]
    assert len(matches)==1 and matches[0]["ref"]==1 and "text" not in matches[0]
    assert "testsecret" not in reader("get_document",{"ref":1})["text"]
    assert reader("get_processing",{"ref":1})["fields"]=={}
    assert len(calls)==2 and calls[-1]["ids"]==[second]
    assert reader("get_document",{})["text"]=="source"


@pytest.mark.parametrize("native",[False,True])
def test_enrich_ocr_tools_only_inside_diagnosis(local,monkeypatch,native):
    from wf_composer.ocr_tools import NAMES
    app,pid=local
    alerts(app,pid)
    def reader(store,pid,args):
        if args.get("model_calls"):
            assert args["call"]==2
            return [dict(id=UID,profile="p",selection=dict(request={"state":"private-evidence"},
                                                          response={"answers":{"a":0.65}}))]
        return [dict(id=UID,profile="p",events=[{"step":"validation_result",
            "detail":{"issues":["private-evidence" if args.get("offset") else "initial"]}}])]
    monkeypatch.setattr(ocr_source,"_read",reader)
    replies=[]
    def invoke(body,on_event=None):
        replies.append(body["action"])
        if native:
            assert tuple(t["name"] for t in body["ocrTools"])==NAMES
            assert not body["writable"]
            assert "private-evidence" in str(on_event.ocr("get_trace",{"page":1}))
            assert on_event.ocr("get_model_calls",{"call":2})["response"]["answers"]["a"]==0.65
            return dict(status="ok",text='{"verdict":"confirmed","summary":"test"}',
                        pi={"turns":["private-evidence"]})
        if len(replies)==1:
            return dict(status="ok",text='{"ocr_tool":"get_trace","args":{"page":1}}')
        assert "private-evidence" in body["prompt"]
        if len(replies)==2:
            return dict(status="ok",text='{"ocr_tool":"get_model_calls","args":{"call":2}}')
        assert "0.65" in body["prompt"]
        return dict(status="ok",text='{"verdict":"confirmed","summary":"test"}')
    if native:
        app.pi.catalog={"test":["checker"]}
        monkeypatch.setattr(app.pi,"_invoke",invoke)
    else:
        app.engine.runner=lambda **kwargs:invoke(dict(kwargs,action="run"))
    app.factory.notify(pid,"/trace "+UID)
    task=app.factory.state(pid)["tasks"][0]["task_id"]
    cfg=app.workflow(task)
    if not native:
        cfg["phases"]["enrich"]["settings"]["ocr_model"]="cli/default"
    rid=app.engine.start(task,cfg)
    for _ in range(300):
        state=app.engine.state(rid)
        if state["status"]!="running":
            break
        time.sleep(.02)
    assert state["status"]=="done",str(state)[:700]
    assert len(replies)==(1 if native else 3)
    with closing(app.store.connect()) as db:
        events=list(db.execute("SELECT payload FROM events WHERE run_id=?",(rid,)))
        assert all("private-evidence" not in row[0] for row in events)


@pytest.mark.parametrize("shared", [True, False])
def test_enrich_session_handoff(local, monkeypatch, shared):
    app,pid=local
    alerts(app,pid)
    primary="private-ocr-source"
    reads=[]
    def reader(store,project,args):
        reads.append(args)
        return [dict(id=UID,profile="p",text=primary)]
    monkeypatch.setattr(ocr_source,"_read",reader)
    calls=[]
    def invoke(body,on_event=None):
        if body["action"]=="preview":
            return dict(status="ok",system="fixture",definitions=body["ocrTools"])
        calls.append((body, getattr(on_event,"ocr",None)))
        if len(calls)==1:
            return dict(status="ok",session_id="diagnosis.jsonl",
                        text=json.dumps(dict(verdict="confirmed",summary="single-diagnosis")))
        return dict(status="ok",session_id=body.get("session_id") or "second.jsonl",
                    text="context pack",pi=dict(turns=[primary] if shared else []))
    app.pi.catalog={"test":["checker","main"]}
    monkeypatch.setattr(app.pi,"_invoke",invoke)
    app.factory.notify(pid,"/trace "+UID)
    task=app.factory.state(pid)["tasks"][0]["task_id"]
    cfg=app.workflow(task)
    enrich=cfg["phases"]["enrich"]
    enrich["model"]="pi/test/main"
    enrich["settings"].update(code_research=True,ocr_prompt="unique-ocr-instruction")
    enrich["model_options"]["executor"]["session"]="continue" if shared else "fresh"
    rid=app.engine.start(task,cfg)
    for _ in range(300):
        state=app.engine.state(rid)
        if state["status"]!="running":
            break
        time.sleep(.02)
    assert state["status"]=="done",str(state)[:700]
    assert len(calls)==2 and len(reads)==1
    (first,ocr),(second,research)=calls
    assert ocr and not first["session_id"] and "unique-ocr-instruction" in first["prompt"]
    assert first["id"]==("main" if shared else "checker")
    assert second["id"]=="main" and second["session_id"]==("diagnosis.jsonl" if shared else None)
    assert bool(second["ocrTools"])==shared and (research is ocr)==shared
    assert "context_pack.md" in second["prompt"] and "unique-ocr-instruction" not in second["prompt"]
    assert primary not in second["prompt"]
    for marker in (UID,"single-diagnosis","Подготовь проверяемую основу"):
        assert (marker in second["prompt"])!=shared,marker
    with closing(app.store.connect()) as db:
        events=list(db.execute("SELECT payload FROM events WHERE run_id=?",(rid,)))
        assert all(primary not in row[0] for row in events)
    for step in ("ocr_agent","ocr_research"):
        data=app.route(["tasks",task,"context"],{},dict(config=cfg,source="enrich",target="enrich",
                       scenario="incoming",step=step),True)
        assert data["resumed"]==(shared and step=="ocr_research")
        assert ("get_trace" in data["tools"])==(shared or step=="ocr_agent")
        assert data["model"]==("pi/test/main" if shared or step=="ocr_research" else "pi/test/checker")


def test_shared_ocr_resumes_after_decision_without_restarting_diagnosis(local,monkeypatch):
    app,pid=local
    alerts(app,pid)
    calls=[]
    def invoke(body,on_event=None):
        calls.append(body)
        if len(calls)==1:
            for _ in range(11):
                on_event.ocr("get_processing",{})
            return dict(status="ok",session_id="held.jsonl",
                        text=json.dumps(dict(verdict="uncertain",summary="needs review")))
        assert body["session_id"]=="held.jsonl"
        assert on_event.ocr("get_document",{})["text"]=="private-source"
        assert on_event.ocr("get_document",{})["text"]=="private-source"
        return dict(status="ok",session_id="held.jsonl",text="accepted")
    app.pi.catalog={"test":["main"]}
    monkeypatch.setattr(app.pi,"_invoke",invoke)
    monkeypatch.setattr(ocr_source,"_read",lambda *a:[dict(id=UID,profile="p",text="private-source")])
    app.factory.notify(pid,"/trace "+UID)
    task=app.factory.state(pid)["tasks"][0]["task_id"]
    cfg=app.workflow(task)
    enrich=cfg["phases"]["enrich"]
    enrich["model"]="pi/test/main"
    enrich["settings"]["code_research"]=True
    enrich["model_options"]["executor"]["session"]="continue"
    rid=app.engine.start(task,cfg)
    def settled():
        for _ in range(300):
            state=app.engine.state(rid)
            if state["status"]!="running":
                return state
            time.sleep(.02)
        pytest.fail("worker did not finish")
    d=settled()["decision"]
    assert d["kind"]=="ocr_decision" and len(calls)==1
    app.engine.decide(rid,d["decision_id"],d["revision"],"accept")
    assert settled()["status"]=="done" and len(calls)==2
