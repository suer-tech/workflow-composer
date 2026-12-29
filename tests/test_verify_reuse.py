import json
from copy import deepcopy

import pytest

from test_impact_scope import case
from wf_composer import impact_scope, phase_quality, story_map, verify_evidence, verify_reuse


@pytest.fixture
def history(case, monkeypatch):
    case.item.update(id="first", phase="verify")
    case.state.update(environment_profile="env1", results=[])
    executions = []

    def run(folder, argv, timeout):
        executions.append(argv)
        return dict(argv=argv, exit_code=1 if "ruff" in argv else 0,
                    output="original log " + str(len(executions)), error="", truncated=False)

    monkeypatch.setattr(phase_quality, "_run", run)
    monkeypatch.setattr(phase_quality, "_python_tool", lambda *args: "python")
    monkeypatch.setattr(phase_quality.environment_setup, "interpreter", lambda *args: None)
    old = phase_quality._verify(case)
    assert len(executions) == 2
    case.state["results"].append(dict(phase="verify", attempt_id="first", story_id=case.sid,
                                      outcome="accepted", snapshot=deepcopy(case.state["snapshot"]), result=old))
    case.item = dict(id="second", phase="verify", recheck=True)
    case.data = {}
    case.executions = executions
    return case


@pytest.mark.parametrize("reuse", [("test",), ("lint",), ("test", "lint"), ()])
def test_executor_decides_for_each_check_on_identical_evidence(history, reuse):
    c = history
    before = deepcopy(c.state["results"][0])
    for choice in c.agent["checks"]:
        if choice["id"].split(":")[0] in reuse:
            choice.update(mode="reuse", files=[], attempt_id="first")
    impact_scope.prepare(c, c.settings)
    # Persisted agent choice survives process restart without replaying the agent.
    c.data = json.loads(json.dumps(c.data))
    result = phase_quality._verify(c)
    assert len(c.executions) == 4 - len(reuse)
    assert len(c.calls) == 2
    assert before == c.state["results"][0]
    for index, row in enumerate(result["checks"]):
        old = before["result"]["checks"][index]
        assert row["exit_code"] == old["exit_code"]
        if row["purpose"] in reuse:
            assert row["reused_from"] == result["evidence"]["checks"][index]["reused_from"] == "first"
            assert row["output"] == old["output"] and row["scope"] == old["scope"]
        else:
            assert "reused_from" not in row and row["output"] != old["output"]
    assert result["observations"] == ["lint exit=1"]
    assert json.loads(c.files["verify.json"])["checks"][1]["exit_code"] == 1
    phase_quality._verify(c)
    assert len(c.executions) == 4 - len(reuse)


@pytest.mark.parametrize("mismatch", ["other_story","tree","base","environment","command","disabled",
                                       "no_output","pending","wrong_attempt","changed_scope","build"])
def test_invalid_references_are_clarified_without_implicit_execution(history, mismatch):
    c = history
    row = c.state["results"][0]
    choice = c.agent["checks"][0]
    choice.update(mode="reuse", files=[], attempt_id="first")
    if mismatch == "other_story":
        row["story_id"] = "B"
    elif mismatch == "tree":
        row["snapshot"]["tree"] = "another"
    elif mismatch == "base":
        row["snapshot"]["head"] = "another"
    elif mismatch == "environment":
        c.state["environment_profile"] = "env2"
    elif mismatch == "command":
        c.state["check_choices"] = {".": {"signature": "another-runner"}}
    elif mismatch == "disabled":
        c.config["phases"]["verify"]["model_options"] = {"executor": {"disabled_tools": ["story_read"]}}
    elif mismatch == "no_output":
        row["result"]["checks"][0].pop("output")
    elif mismatch == "pending":
        row["outcome"] = "pending"
    elif mismatch == "wrong_attempt":
        choice["attempt_id"] = "nonexistent"
    elif mismatch == "changed_scope":
        choice["files"] = ["tests/test_other.py"]
    elif mismatch == "build":
        row["phase"] = "build"
    with pytest.raises(ValueError, match="attempt_id"):
        phase_quality._verify(c)
    assert len(c.executions) == 2 and len(c.calls) == 3


def test_missing_source_after_selection_never_runs_instead(history):
    c = history
    c.agent["checks"][0].update(mode="reuse", files=[], attempt_id="first")
    impact_scope.prepare(c, c.settings)
    c.state["results"].clear()
    with pytest.raises(ValueError, match="Исходный замер"):
        phase_quality._verify(c)
    assert len(c.executions) == 2


def test_fixed_measurement_reuses_original_metrics_only_with_matching_command(case, monkeypatch):
    case.settings.update(checks=["coverage"])
    case.commands.append(dict(purpose="coverage", language="python", argv=["coverage", "json"]))
    case.item.update(id="initial", phase="verify")
    monkeypatch.setattr(phase_quality.measurement_recovery, "missing_tool", lambda *_: None)
    monkeypatch.setattr(phase_quality, "_run", lambda cwd, argv, timeout: dict(
        argv=argv, output='{"coverage":{"code":81}}', exit_code=0, error=""))
    first = phase_quality._verify(case)
    case.state["results"] = [dict(phase="verify", attempt_id="initial", story_id=case.sid,
                                  outcome="accepted", snapshot=case.state["snapshot"], result=first)]
    case.item = dict(id="second", phase="verify")
    case.data = {}
    case.agent.update(checks=[dict(id="coverage:1", mode="reuse", attempt_id="initial")])
    monkeypatch.setattr(phase_quality, "_run", lambda *args: pytest.fail("unexpected command"))
    result = phase_quality._verify(case)
    assert result["checks"][0]["reused_from"] == "initial"
    assert result["coverage"] == {"code": 81}
    case.commands[0]["argv"] = ["coverage", "json", "--pretty-print"]
    with pytest.raises(ValueError, match="Изменилась команда"):
        phase_quality._verify(case)


def test_off_tree_measurement_cannot_outlive_its_input(case, monkeypatch):
    case.settings.update(checks=["dast"])
    case.item.update(id="initial", phase="verify")
    har = case.workspace / ".wf-composer/observations/app.har"
    har.parent.mkdir(parents=True)
    har.write_text("first recording")
    monkeypatch.setattr(phase_quality, "_run", lambda cwd, argv, timeout: dict(
        argv=argv, output='{"findings":[]}', exit_code=0, error=""))
    first = phase_quality._verify(case)
    case.state["results"] = [dict(phase="verify", attempt_id="initial", story_id=case.sid,
                                  outcome="accepted", snapshot=case.state["snapshot"], result=first)]
    case.item = dict(id="second", phase="verify")
    case.data = {}
    case.agent.update(checks=[dict(id="dast:1", mode="reuse", attempt_id="initial")])
    impact_scope.prepare(case, case.settings)
    assert case.data["impact_scope"]["checks"][0]["mode"] == "reuse"
    har.write_text("changed recording")
    with pytest.raises(ValueError, match="Исходный замер"):
        phase_quality._verify(case)


def test_reused_pytest_links_only_to_the_corrected_graph(history):
    c = history
    c.state["factory"] = {"ocr_proof": True}
    row = c.state["results"][0]
    old, new = "flowchart TD\nA --> B", "flowchart TD\nA --> C"
    base = row["snapshot"]
    item = impact_scope.discover_checks(c, "test", None, c.settings)[0]
    row["result"]["checks"][0]["binding"] = verify_reuse.binding(c, item, "test")
    proof = dict(base=base["head"], tree=base["tree"], command=["pytest"], pytest_exit=0,
                 passed=["test_service"], skipped=[], excluded=[], missing=[], ok=True, changed={},
                 map_sha256=story_map.digest(old),
                 evidence=[dict(file="svc/model.py", arc=[1, 2], tests=["test_service"])])
    row["result"]["branch_report"] = proof
    c.files["test_paths.md"] = new
    c.read = c.files.get
    c.data["branch_map"] = {"artifact": "test_paths.md", "sha256": story_map.digest(new)}
    for choice in c.agent["checks"]:
        choice.update(mode="reuse", files=[], attempt_id="first")
    result = phase_quality._verify(c)
    assert len(c.executions) == 2
    assert proof["map_sha256"] == story_map.digest(old)
    assert result["branch_report"]["reused_from"]["map_sha256"] == proof["map_sha256"]
    assert result["branch_report"]["map_sha256"] == story_map.digest(new)
    result = story_map.publish(c, result, {"branch_links": {"C1": "A>C"}})
    verify_evidence.validate_links(c, json.loads(c.files["verify.json"]))
    assert "A>C · C1" in c.read("test_paths.md") and "A>B" not in c.read("test_paths.md")
    assert "замеры из Verify first" in c.read("test_paths.md")
