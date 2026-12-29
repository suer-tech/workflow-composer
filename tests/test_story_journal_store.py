"""Replay public outputs in temporary local stores only. No worker or provider required."""
import hashlib
import json

import pytest

from wf_composer.engine_storage import SCHEMA, dump, now
from wf_composer.store import Store
from wf_composer.story_journal import query, save_version


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "store.sqlite")
    state = {
        "stories": [{"id": "S1", "title": "First"}, {"id": "S2", "title": "Other"}],
        "queue": [{"calls": {"private": "do not read"}}],
        "results": [
            {"attempt_id": "first", "phase": "build", "story_id": "S1", "outcome": "accepted",
             "result": {"changed_paths": ["alpha.py"], "build_checks": [{"output": "private log"}]}},
            {"attempt_id": "again", "phase": "build", "story_id": "S1", "outcome": "rejected",
             "revision_of": "first", "snapshot": {"tree": "tree-2"},
             "reviews": [{"reviewer": "judge", "feedback": "Missing case", "verdict": "reject"}],
             "result": {"changed_paths": ["beta.py"]}},
            {"attempt_id": "other", "phase": "verify", "story_id": "S2", "outcome": "accepted",
             "result": {"decision": {"route": "review", "reason": "other result"}}},
        ],
        "findings": [{"id": "F001", "phase": "build", "story_id": "S1", "text": "Missing case",
                      "severity": "substantive", "status": "fixed",
                      "history": [{"at": now(), "attempt": "first", "status": "open"},
                                  {"at": now(), "attempt": "again", "status": "fixed"}]}],
    }
    with store.transaction() as db:
        for statement in SCHEMA:
            db.execute(statement)
        db.execute("INSERT INTO projects(id,path,key,name) VALUES ('p',?,'TEST','Test')", (str(tmp_path),))
        db.execute("INSERT INTO tasks(id,project_id,prompt,number,slug) VALUES ('t','p','test',1,'task')")
        for rid in ("run", "old"):
            db.execute("""INSERT INTO runs(run_id,task_id,project_id,workspace,status,revision,config_json,
                           state_json,created_at,updated_at) VALUES (?,'t','p',?,'done',1,'{}',?,?,?)""",
                       (rid, str(tmp_path), dump(state), now(), now()))
    return store


def event(store, event_type, *, sid="S1", phase="build", run="run", **data):
    with store.transaction() as db:
        cursor = db.execute("""INSERT INTO events(run_id,task_id,story_id,phase,kind,payload,created_at)
                            VALUES (?,'t',?,?,?,?,?)""", (run, sid, phase, event_type, dump(data), now()))
        return "e" + str(cursor.lastrowid)


def test_archived_versions_are_read_by_event_even_when_a_single_attempt_rewrites_a_path(store):
    old = save_version(store, "Initial note")
    new = save_version(store, "Edited note")
    assert old == save_version(store, "Initial note") == hashlib.sha256(b"Initial note").hexdigest()
    fields = {"name": "implementation.md", "path": "same", "attempt_id": "first"}
    first = event(store, "artifact", **fields, version=old)
    last = event(store, "artifact", **fields, version=new)
    with store.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM story_versions").fetchone()[0] == 2
    result = query(store, "run", "S1", {"section": "artifacts"})
    assert [(i["version"], i["id"]) for i in result["items"]] == [(2, last), (1, first)]
    read = {"action": "read", "name": fields["name"], "attempt_id": "first"}
    assert query(store, "run", "S1", read)["text"] == "Edited note"
    assert query(store, "run", "S1", dict(read, version=1))["text"] == "Initial note"
    assert query(store, "run", "S1", {"action": "read", "id": first})["text"] == "Initial note"
    with store.transaction() as db:
        db.execute("UPDATE story_versions SET content=? WHERE digest=?", (b"invalid", old))
    missing = query(store, "run", "S1", dict(read, version=1))
    assert not missing["item"]["available"] and not missing["text"]


def test_agents_can_read_only_the_permitted_run_story_and_shared_outputs(store):
    same = {"name": "plan.md", "phase": "plan", "attempt_id": "shared"}
    shared = event(store, "artifact", **same, sid=None, version=save_version(store, "shared plan"))
    other = event(store, "artifact", **same, sid="S2", version=save_version(store, "other story"))
    prior = event(store, "artifact", **same, run="old", version=save_version(store, "other run"))
    hidden = event(store, "artifact", name="brief.md", attempt_id="first", version=save_version(store, "hidden"))
    note = event(store, "story_note", text="Fresh note", title="Reminder", agent="judge", attempt_id="again")
    event(store, "story_note", text="Unknown note", title="Other", sid="S2")
    event(store, "call_started", request={"response": "private", "prompt": "private"})
    event(store, "agent_message", text="private")
    event(store, "story_access", agent="judge", tool="story_read", name="plan.md", entry_id=shared)
    allowed = {"plan.md"}
    listing = query(store, "run", "S1", {}, allowed=allowed)
    assert "stories" not in listing and "attempts" not in listing
    assert [s["id"] for s in query(store, "run", "S1", {})["stories"]] == ["S1", "S2"]
    assert {i["id"] for i in listing["items"] if i["kind"] != "attempt"} == {shared, note}
    for denied in (other, prior, hidden):
        with pytest.raises(ValueError):
            query(store, "run", "S1", {"action": "read", "id": denied}, allowed=allowed)
    with pytest.raises(ValueError):
        query(store, "run", "S1", {"story_id": "S2"}, allowed=allowed)
    assert query(store, "run", None, {"action": "read", "id": shared}, allowed=allowed)["text"] == "shared plan"
    assert query(store, "run", None, {"section": "notes"}, allowed=allowed)["total"] == 0
    assert query(store, "run", "S1", {"section": "artifacts"}, allowed=set())["total"] == 0
    assert query(store, "run", None, {"section": "notes"})["total"] == 2
    assert query(store, "run", "S1", {"action": "search", "query": "private"})["total"] == 0
    access = query(store, "run", "S1", {"section": "access"}, allowed=allowed)["items"][0]
    assert access["tool"] == "story_read" and access["entry_id"] == shared
    assert "plan.md" in access["summary"]


@pytest.mark.parametrize("status", ["waiting", "running", "stopped", "failed"])
def test_older_unfinished_attempt_is_never_the_current_attempt(store, status):
    event(store, "phase_started", attempt_id="aborted")
    event(store, "phase_started", attempt_id="current")
    with store.transaction() as db:
        db.execute("""UPDATE runs SET status=?,state_json=json_set(state_json,'$.queue[0].id','current')
                      WHERE run_id='run'""", (status,))
    listing = query(store, "run", "S1", {"section": "attempts"})
    outcomes = {r["attempt_id"]: r["outcome"] for r in listing["attempts"]}
    assert outcomes == {"aborted": "interrupted", "current": status, "first": "accepted", "again": "rejected"}


def test_human_answers_and_accepted_routes_are_scoped_and_do_not_export_arbitrary_args(store):
    event(store, "phase_started", phase="verify", attempt_id="assessment")
    event(store, "waiting", phase="verify", decision_id="q1", kind="quality_intervention",
          details={"raw": "do-not-export"}, prompt="do-not-export")
    accepted = event(store, "decision", phase="verify", decision_id="q1", action="answer",
                     args={"answer": "Test these two inputs\npassword=do-not-export",
                           "note": "do-not-export", "raw": "do-not-export"})
    event(store, "verify_route", phase="verify", attempt_id="assessment", actor="agent",
          route="build", reason="Revise comparator")
    event(store, "waiting", sid=None, phase="approve", decision_id="q2", kind="approve")
    event(store, "decision", sid=None, phase="approve", decision_id="q2", action="rework",
          args={"story_ids": ["S2"], "return_phases": {"S2": "plan"}, "feedback": "Only for S2"})
    event(store, "waiting", sid=None, phase="approve", decision_id="q3", kind="approve")
    event(store, "decision", sid=None, phase="approve", decision_id="q3", action="rework",
          args={"story_ids": ["S1", "S2"], "return_phases": {"S2": "plan"}, "feedback": "Grouped feedback"})
    output = query(store, "run", "S1", {"kind": "decision"}, allowed={"verify.json"})
    assert len(output["items"]) == 3
    data = dump(output)
    assert all(x not in data for x in ("do-not-export", "Only for S2", "Grouped feedback"))
    assert "Revise comparator" in data and "Test these two inputs" in data
    detail = query(store, "run", "S1", {"action": "read", "id": accepted})
    assert "do-not-export" not in detail["text"]
    assert detail["item"]["attempt_id"] == "assessment" and detail["item"]["actor"] == "human"
    second = query(store, "run", "S2", {"kind": "decision"})
    assert "Only for S2" in dump(second) and "→ plan" in dump(second)
    assert query(store, "run", None, {"kind": "decision"}, allowed=set())["total"] == 0


def test_legacy_artifacts_use_only_the_original_attempt_path_and_never_alias_replaced_writes(store, tmp_path):
    scope = hashlib.sha256(b"S1").hexdigest()[:20]
    path = tmp_path / ".wf-composer" / "runs" / "run" / scope / "first" / "implementation.md"
    path.parent.mkdir(parents=True)
    path.write_text("final stored version", encoding="utf-8")
    event(store, "phase_started", attempt_id="first")
    values = {"name": path.name, "path": path.relative_to(tmp_path).as_posix()}
    replaced = event(store, "artifact", **values)
    latest = event(store, "artifact", **values)
    read = {"action": "read", "id": replaced}
    assert query(store, "run", "S1", read)["item"]["available"] is False
    assert query(store, "run", "S1", dict(read, id=latest))["text"] == "final stored version"
    for bad_path in ("../store.sqlite", str(path), values["path"].replace("/run/", "/old/"),
                     values["path"].replace("/first/", "/again/")):
        rogue = event(store, "artifact", name=path.name, path=bad_path)
        assert not query(store, "run", "S1", dict(read, id=rogue))["text"]


def test_attempts_findings_and_long_logs_are_searchable_without_automatic_injection(store):
    body = "Ruff log\n" * 130_000 + "НУЖНАЯ СТРОКА"
    event(store, "artifact", name="result.log", attempt_id="again", version=save_version(store, body))
    event(store, "story_note", title="Follow-up", text="One line\npassword=do-not-show\nLast line", agent="judge")
    args = {"action": "search", "section": "artifacts", "query": "нужная", "attempt_id": "again"}
    result = query(store, "run", "S1", args)
    entry, = result["items"]
    assert entry["match_offset"] == body.index("НУЖНАЯ")
    assert "НУЖНАЯ" in entry["summary"]
    page = query(store, "run", "S1", {"action": "read", "id": entry["id"], "offset": 1, "limit": 124})
    assert page["text"] == body[1:125] and page["next_offset"] == 125 and page["total"] == len(body)
    assert query(store, "run", "S1", {"action": "search", "query": "do-not-show"})["total"] == 0
    records = query(store, "run", "S1", {"section": "attempts", "limit": 1})
    assert records["total"] == 2 and records["next_offset"] == 1
    detail = query(store, "run", "S1", {"action": "read", "id": "attempt:again"})
    attempt = json.loads(detail["text"])
    assert attempt["tree"] == "tree-2" and attempt["revision_of"] == "first"
    assert attempt["paths"] == ["beta.py"] and attempt["reviews"][0]["feedback"] == "Missing case"
    findings = query(store, "run", "S1", {"action": "search", "query": "case", "section": "findings"})
    assert findings["items"][0]["status"] == "fixed"
    assert query(store, "run", "S1", {"attempt_id": "first", "section": "findings"})["total"] == 1
    assert "private" not in json.dumps(records)


def test_old_attempt_summaries_expose_measurements_and_reviewer_votes_without_raw_logs(store):
    results = [
        {"phase": "verify", "attempt_id": "verify", "story_id": "S1",
         "result": {"checks": [{"purpose": "test", "exit_code": 1, "output": "private log"}]}},
        {"phase": "review", "attempt_id": "review", "story_id": "S1",
         "result": {"judgments": [{"role": "correctness", "verdict": "reject", "feedback": "Missing guard",
                                   "request": "private input"}],
                    "revision": {"role": "adversarial", "verdict": "pass", "feedback": "Guard exists",
                                 "reviewed_attempts": ["verify"]}}},
    ]
    with store.transaction() as db:
        db.execute("""UPDATE runs SET state_json=json_set(state_json,'$.results',json(?))
                      WHERE run_id='run'""", (dump(results),))
    event(store, "phase_started", phase="verify", attempt_id="verify")
    event(store, "phase_rejected", phase="verify", attempt_id="verify")
    verify = query(store, "run", "S1", {"action": "read", "id": "attempt:verify"})
    assert verify["item"]["outcome"] == "rejected" and "exit 1" in verify["item"]["summary"]
    assert "private" not in verify["text"]
    review = query(store, "run", "S1", {"action": "read", "id": "attempt:review"})
    assert "Guard exists" in review["text"] and "Missing guard" in review["text"]
    assert "reviewed_attempts" in review["text"] and "verify" in review["text"]
    assert "private" not in review["text"]


def test_pinned_assignment_scope_and_redaction(store):
    with store.transaction() as db:
        db.execute("""UPDATE runs SET state_json=json_set(state_json,
                      '$.task.prompt','Original request', '$.task.id','base',
                      '$.stories[0].description','First criteria',
                      '$.stories[1].description','Other priority') WHERE run_id='run'""")
    common = {"action":"list","section":"assignment"}
    page=query(store, "run", "S1", common, allowed={"@task","@story"})
    assert {v["id"] for v in page["items"]} == {"assignment:task","assignment:story:S1"}
    assert "Other priority" not in dump(page)
    assert not query(store, "run", "S1", common, allowed=set())["items"]
    assert query(store, "run", None, common, allowed={"@task"})["total"] == 1
    assert query(store, "run", None, common)["total"] == 3


def test_live_check_is_readable_without_a_completed_phase(store):
    from types import SimpleNamespace
    from wf_composer.journal_tools import check_evidence
    output = "Begin check log" + "output " * 9000 + "end check log"
    ctx = SimpleNamespace(engine=SimpleNamespace(store=store), item={"id":"again"})
    check = dict(status="passed",purpose="test",exit_code=0)
    response = check_evidence(ctx,dict(check,output=output,files=["a.py"]),check,["story_read"])
    event(store, "agent_message", check=check, call_id="abc")
    assert len(response["output"]) < 3000 and "end check log" in response["output"]
    params = dict(action="read",id=response["journal_id"],limit=21)
    assert query(store,"run","S1",params,allowed=set())["text"] == output[:21]
    with pytest.raises(ValueError):
        query(store,"run","S2",params,allowed=set())
    page=query(store,"run","S1",dict(section="checks"),allowed=set())
    assert page["items"][0]["summary"]=="a.py" and output not in dump(page)

def test_profile_shared_for_next_story_and_prior_diagnosis_is_scoped(store):
    item = event(store, "artifact", name="environment.json", path="profile",
                 attempt_id="first", shared_environment=True, version=save_version(store, "approved profile"))
    event(store, "environment_recovery", phase="verify", status="unchanged", purpose="test",
          text="No dependency missing", reason="Assertion failed")
    event(store, "artifact", name="other.log", path="private", attempt_id="first",
          version=save_version(store, "private data"))
    args=dict(action="read", id=item)
    assert query(store, "run", "S2", args, allowed={"environment.json"})["text"]=="approved profile"
    assert query(store, "run", "S2", {"section":"artifacts"})["total"] == 1
    assert query(store, "run", "S2", {"section":"artifacts"}, allowed=set())["total"] == 0
    args=dict(action="search", query="Assertion failed")
    assert query(store, "run", "S1", args)["total"]==1
    assert query(store, "run", "S2", args)["total"]==0
