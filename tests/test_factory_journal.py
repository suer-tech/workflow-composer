from contextlib import closing
from types import SimpleNamespace
from uuid import uuid4

import pytest

from test_factory import UID, alerts, local
from wf_composer import factory_journal as j, journal_memory, journal_observation, journal_tools, projects


@pytest.fixture
def register(local):
    app, pid = local
    alerts(app, pid)
    app.factory.notify(pid, "/trace " + UID)

    def get(**query):
        return app.route(["projects", pid, "factory-journal"], query, {}, False)

    first = get()["rows"][0]

    def save(action, **data):
        payload = dict(id=first["id"], revision=get()["revision"], request_id=uuid4().hex, action=action)
        return app.route(["projects", pid, "factory-journal"], {}, payload | data, True)

    return app, pid, first, get, save


def test_source_scope_link_undo_version_and_backup(register, tmp_path):
    import sqlite3
    from wf_composer.store import Store

    app, pid, r, get, save = register
    app.factory.notify(pid, "/trace " + UID)
    assert get(view="baseline")["tasks"] == 1
    assert get(q=UID)["rows"][0]["signals"] == 1
    key = r["id"]
    other = projects.open_project(app.store, tmp_path / "other")["id"]
    with pytest.raises(KeyError):
        j.get(app.store, other, dict(id=key))
    body = dict(mode="share", reason="Same source", task_id=r["latest"]["task_id"], request_id="retry")
    event = save("link", **body)
    assert save("link", **body) == event
    assert get()["total"] == 2
    with pytest.raises(ValueError):
        save("link", **(body | dict(request_id="late", revision=0)))
    target = event["data"]["target"]
    assert get(id=target)["history"][0]["action"] == "linked"
    save("undo", change=event["id"], reason="Wrong link")
    assert get()["total"] == 1
    assert get(id=target)["archived"]
    with pytest.raises(ValueError):
        save("undo", change=event["id"], reason="Again")
    copy = tmp_path / "restored.sqlite3"
    with closing(app.store.connect()) as src, closing(sqlite3.connect(copy)) as dst:
        src.backup(dst)
    restored = Store(copy)
    with restored.transaction() as con:
        j.install(con)
    assert j.get(restored, pid, dict(id=key)) == get(id=key)


def test_archive_and_export_rules_only(register, tmp_path):
    app, pid, r, get, save = register
    with app.store.transaction() as con:
        for i in range(63):
            task = projects.insert_task(con, pid, "Дефект " + str(i))
            check = con.execute(
                "INSERT INTO factory_checks(project_id,status,started) VALUES(?,'done',?)", (pid, 1 + i)
            ).lastrowid
            con.execute(
                "INSERT INTO factory_tasks VALUES (?,?,?,?,'created',NULL,NULL)",
                (pid, str(i), check, task["id"]),
            )
    pages = [get(offset=n) for n in (0, 30, 60)]
    assert len({i["id"] for page in pages for i in page["rows"]}) == 64
    assert get(q="дефект 19")["total"] == 1
    save(
        "plan",
        environment="production",
        since="2026-01-01",
        criteria="similar",
        sufficiency="confirmed",
        profile="rtk",
        source="ocr",
        before="private1",
        after="private2",
        portable=True,
        scheduled=True,
    )
    template = app.factory.export(pid)
    (rule,) = template["observation_rules"]
    assert set(rule) == {"profile", "population", "criteria", "sufficiency", "source"}
    other = projects.open_project(app.store, tmp_path / "other")["id"]
    app.factory.save(other, template, importing=True)
    assert app.factory.export(other)["observation_rules"] == [rule]
    assert not journal_observation.due(app.store)
    assert not j.get(app.store, other, {})["rows"]


def test_production_and_observation(register):
    app, pid, r, get, save = register
    key = r["id"]
    at = "2026-01-01T10:00:00Z"
    assert r["delivery"] == "unknown"
    dep = dict(environment="production", component="worker", measured_at=at, evidence="owner confirmation")
    save("deployment", status="not_deployed", **dep)
    assert get()["rows"][0]["delivery"] == "not_deployed"
    save("deployment", status="partial", release="v2", **dep)
    save("deployment", status="deployed", release="v3", **(dep | dict(environment="test")))
    assert get()["rows"][0]["delivery"] == "partial"
    plan = dict(
        environment="production",
        since=at,
        criteria="same profile",
        sufficiency="review",
        source="manual",
        before="v1",
        after="v2",
        population="cohort",
    )
    save("plan", **plan)

    def report(**q):
        return get(id=key, **q)["monitoring"]

    assert report()["delta"] is None
    samples = [
        dict(
            id=str(n),
            at=at,
            document=str(n),
            revision="v1" if n < 140 else "v2",
            outcome="confirmed" if n < 7 else "clear" if n < 470 else "unknown",
            evidence="operator",
        )
        for n in range(488)
    ]
    samples += [
        dict(samples[0], id="uncertain", revision=""),
        dict(samples[0], id="duplicate", outcome="excluded"),
    ]
    save("samples", version=1, samples=samples)
    save("samples", version=1, samples=samples[:1])
    s = report()
    assert s["groups"]["before"]["eligible"] == 140
    assert s["groups"]["before"]["confirmed"] == 7
    assert s["groups"]["before"]["excluded"] == 1
    assert s["groups"]["after"]["eligible"] == 348
    assert s["groups"]["after"]["known"] == 330
    assert s["groups"]["unassigned"]["total"] == 1
    assert s["delta"] == pytest.approx(-0.05) and s["reduction"] == 1
    save("samples", version=1, samples=[dict(samples[482], outcome="confirmed")])
    assert report()["groups"]["after"]["confirmed"] == 1
    save("deployment", status="rollback", release="v1", **dep)
    save("plan", **(plan | dict(criteria="narrower")))
    assert report()["delta"] is None and report(plan=1)["groups"]["after"]["known"] == 331
    assert get()["rows"][0]["delivery"] == "rollback"
    with pytest.raises(ValueError):
        save("samples", version=1, samples=samples[:1])


def test_scan_is_opt_in_read_only_and_preserves_manual_review(register, monkeypatch):
    app, pid, r, get, save = register
    key = r["id"]
    at = "2026-01-01T10:00:00Z"
    save(
        "plan",
        environment="production",
        criteria="RTK",
        sufficiency="check",
        source="ocr",
        profile="rtk",
        since=at,
        before="v1",
        after="v2",
        scheduled=True,
    )
    assert not journal_observation.due(app.store)

    def fake(store, project, args):
        assert pid == project and args["journal"]
        return [dict(id="run", at=at, processor="v2")]

    monkeypatch.setattr(journal_observation.ocr_source, "_read", fake)
    assert journal_observation.scan(app.store, pid, key)["added"] == 1
    assert get(id=key)["monitoring"]["groups"]["unassigned"]["total"] == 1
    save(
        "samples",
        version=1,
        samples=[dict(id="run", at=at, revision="v2", evidence="operator", outcome="clear")],
    )
    assert journal_observation.scan(app.store, pid, key)["added"] == 0
    assert get(id=key)["monitoring"]["groups"]["after"]["known"] == 1
    assert get(id=key)["monitoring"]["groups"]["after"]["rate"] is None
    assert get(view="baseline")["tasks"] == 1


def test_agent_access_read_only_and_isolated(register):
    app, pid, r, get, save = register
    ctx = SimpleNamespace(
        state={},
        task=dict(project_id=pid, id=r["latest"]["task_id"]),
        engine=app.engine,
        phase="enrich",
        run_id="fresh",
        config={},
    )
    args = dict(action="read", id=r["id"])

    def read():
        return journal_memory.access(ctx, args, {}, lambda *a: None)

    body = dict(
        title="Finding",
        cause="Fact",
        analysis="confirmed",
        reason="Reason",
        evidence="id",
        observation="pending",
    )
    save("assessment", **body)
    assert not read()["items"]
    save("assessment", published=True, **body)
    assert read()["items"][0]["cause"] == "Fact"
    for role in ("judge", "executor"):
        assert "project_journal" in journal_tools.for_run(ctx, "phase", role)
    assert "project_journal" not in journal_tools.enabled("build", "phase", ["read_artifact"])
    ctx.state = {"factory": {"isolated_history": True}}
    assert "error" in read()
    assert "project_journal" not in journal_tools.for_run(ctx, "phase", "judge")


def test_quality_manual_acceptance_before_task(register, monkeypatch):
    app, pid, r, get, save = register
    monkeypatch.setattr(app.engine, "_launch", lambda rid: None)
    tid = r["latest"]["task_id"]
    rid = app.engine.start(tid, app.workflow(tid))
    report = get(view="quality", compare=rid)
    assert report["total"] == 1 and report["compare"][0]["manifest"]["schema"] == 1
    assert report["compare"][0]["manifest"]["incidents"] == [r["id"]]
    with pytest.raises(ValueError):
        get(view="quality", compare="unknown")
    key = "Q-trial"
    save("finding", id=key, title="Trial", scope="project", reason="Question", runs=[rid])

    def runner(**kwargs):
        assert not kwargs["writable"] and UID not in kwargs["prompt"]
        return dict(status="ok", text="Further observations needed")

    monkeypatch.setattr(app.engine, "runner", runner)
    app.route(
        ["projects", pid, "journal-analysis"],
        {},
        dict(id=key, revision=get()["revision"], request_id="trial"),
        True,
    )
    with pytest.raises(ValueError):
        save("create_task", id=key, reason="Too early")
    save("resolve", id=key, decision="accept", reason="Approved")
    task = save("create_task", id=key, reason="Investigate")["data"]["task_id"]
    assert task != tid
    save("evaluate", id=key, reason="Compare", result="insufficient", evidence="sample")
    assert get(view="quality")["findings"][-1]["action"] == "evaluate"
    assert get(view="baseline")["tasks"] == 1


def test_factory_effect_and_owner_decision_for_each_outcome(register, monkeypatch):
    app, pid, r, get, save = register
    monkeypatch.setattr(app.engine, "_launch", lambda rid: None)
    tid = r["latest"]["task_id"]
    rid = app.engine.start(tid, app.workflow(tid))
    for result, decision in [
        ("effective", "keep"),
        ("unchanged", "revisit"),
        ("insufficient", "revisit"),
        ("regression", "rollback_requested"),
    ]:
        key = "Q-" + result
        save("finding", id=key, title="Time and quality", scope="factory", reason="Compare", runs=[rid])
        save(
            "improvement",
            id=key,
            reason="Change proposal",
            check="Recheck quality",
            rollback="Previous version",
        )
        save("resolve", id=key, decision="accept", reason="Approved")
        with pytest.raises(ValueError):
            save("create_task", id=key, reason="Wrong project")
        save("associate", id=key, reason="Applied in a test", evidence="Configuration", version=1)
        save("evaluate", id=key, result=result, evidence="Comparison", reason="Outcome")
        save("conclusion", id=key, decision=decision, reason="Owner decision")
        history = [row for row in get(view="quality")["findings"] if row["subject"] == key]
        assert history[-2]["data"]["result"] == result
        assert history[-1]["data"]["decision"] == decision and history[-1]["actor"] == "operator"
        assert history[0]["data"]["runs"] == [rid]
    assert get(view="baseline")["tasks"] == 1
