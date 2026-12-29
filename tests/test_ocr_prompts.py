"""OCR prompt hand-offs without a provider, server or document data."""
from pathlib import Path
import json
import sys

import pytest

import test_pipeline_engine as support
from wf_composer.model_context import compose
from wf_composer.settings import SettingsService


def ocr_profile():
    return json.loads((Path(__file__).parents[1] / "examples/ocr-monitoring.workflow.json").read_bytes())


@pytest.fixture
def case():
    c = support.EngineTests()
    c.setUp()
    try:
        yield c
    finally:
        c.doCleanups()


def test_ocr_isolated_stages_and_reviewers_receive_only_their_own_assignment(case):
    c = case
    profile = ocr_profile()
    cfg = c.cfg = profile["config"]
    phases = cfg["phases"]
    phases["architect"]["enabled"] = True
    phases["approve"]["enabled"] = phases["enrich"]["enabled"] = False
    phases["verify"]["settings"].update(checks=["test"], directory=".")
    phases["review"]["settings"]["clean_runs_required"] = 1
    for phase in ("test_first", "build"):
        phases[phase]["model_options"] = {"executor": {"session": "fresh"}}
    instructions = profile["prompts"]
    SettingsService(c.store).save_project_workflow(c.project["id"], cfg, [
        dict(phase=p, role=r, text=t) for p, roles in instructions.items() for r, t in roles.items()
    ])
    root = Path(c.project["path"])
    (root / "context_pack.md").write_text("Enrich evidence.", encoding="utf-8")

    def run(**kwargs):
        result = c.run_model(**kwargs)
        message = kwargs["prompt"]
        if "Produce a technical design" in message:
            result["text"] = "Architecture evidence."
        elif "Planning engine" in message:
            result["text"] = "Accepted plan."
        elif "Design tests for the story" in message:
            result["text"] = "flowchart TD\nA -->|preserve| B"
        elif "Write runnable tests" in message:
            (Path(kwargs["workspace"]) / "test_fields.py").write_text("def test_fields(): assert 1")
            result["text"] = "Check retained fields."
        elif "Challenge these findings" in message:
            result["text"]=json.dumps({"verdict":"pass","feedback":"Confirmed"})
        return result

    from wf_composer.git_ops import initialize_repo,initial_commit
    initialize_repo(root)
    initial_commit(c.project,["context_pack.md"])
    cfg["completion"]["auto_commit"]=False
    c.engine.runner = run
    cmd = dict(language="python", purpose="test", argv=[sys.executable, "-c", "print('verify-evidence')"])
    c.wait(c.start(commands=[cmd]), "done")
    assert all(not call.get("session_id") for call in c.calls)
    design, plan, graph, tests, build, classify, verify, correct, security, coverage, challenge = [call["prompt"] for call in c.calls]
    assert "Verify · анализ результатов" in verify and "verify-evidence" in verify
    assert "Check retained fields." in verify and "Updated first.txt" in verify
    for message in (design, plan, graph, tests, build, classify, correct, coverage):
        assert message.count(c.task["prompt"]) == 1
        assert message.count("Enrich evidence.") == 1
        assert "install missing" not in message.lower()
    assert "Architecture evidence." in plan
    for message in (graph, tests, build, classify, correct, coverage):
        assert "Accepted plan." in message and "Architecture evidence." in message
    assert "flowchart TD" in tests and "Write runnable" not in graph
    assert "Check retained fields." in build and "Check retained fields." in coverage
    assert "Check retained fields." not in correct and "Check retained fields." not in classify
    assert instructions["build"]["executor"] in build
    assert instructions["build"]["executor"] not in classify and "Classify changes" in classify
    assert "Challenge these findings" in challenge
    for name, message in (("correctness", correct), ("security",security), ("test_completeness", coverage)):
        assert "first.txt" in message and "verify-evidence" in message
        assert instructions["review"]["executor"] not in message
        for role in ("correctness", "security", "test_completeness"):
            assert (instructions["review"]["reviewer:" + role] in message) == (role == name)


def test_scoped_layers_and_synthetic_story_respect_input_settings():
    cfg = ocr_profile()["config"]
    task = dict(id="T", prompt="notice")
    story = dict(id="T", title="notice", description="notice")
    files = {"test_design.md":"test descriptions", "changes.json":json.dumps({
        "changed_paths":["parser.py"], "build_checks":["obsolete log"]})}
    cfg["phases"]["review"]["input_exclusions"] = {
        "reviewer:test_completeness": ["task", "test_design.md"],
        "reviewer:correctness": ["changes.json", "story", "task"]}
    def request(role):
        return compose(cfg, {}, "review", task, story, files, "Review", role="reviewer", reviewer=role)[0]
    tests = request("test_completeness")
    assert tests.count("notice") == 1 and "parser.py" in tests
    assert "test descriptions" not in tests and "obsolete log" not in tests
    correctness = request("correctness")
    assert [p["label"] for p in correctness.parts] == ["Основания решения", "Задание ревьюеру"]
    assert correctness.parts[-1]["text"] == "Review"
    assert "notice" not in correctness and "parser.py" not in correctness


def test_plan_gate_gets_evidence_and_separate_decomposition_does_not_repeat_plan_request():
    from wf_composer.model_context import Prompt, part
    cfg = ocr_profile()["config"]
    task = dict(id="T", prompt="notification")
    docs = {"context_pack.md":"diagnosis", "architecture.md":"decision"}
    prompts = {"plan":{"executor":{"text":"write plan"}}}
    gate = Prompt([part("Результат фазы", "plan", "proposal")])
    decomposition = Prompt([part("Принятый план", "plan", "accepted plan")])
    security, _ = compose(cfg, prompts, "plan", task, None, docs, gate, role="reviewer", reviewer="security")
    message, _ = compose(cfg, prompts, "plan", task, None, docs, decomposition, stage="decomposition")
    assert "decision" in security and "diagnosis" in security
    assert "write plan" not in message and "accepted plan" in message
    assert "diagnosis" in message and "decision" in message


@pytest.mark.parametrize(("phase", "name"), [
    ("test_first", "test_paths.md"), ("build", "implementation.md"), ("review", "verify.json")])
def test_reviewer_receives_gate_evidence_once_and_can_exclude_it(phase, name):
    from wf_composer.model_context import Prompt, part
    cfg = ocr_profile()["config"]
    request = Prompt([part("Результат фазы", phase, "proposed output")])
    task = dict(id="T", prompt="original task")
    def gate():
        return compose(cfg, {}, phase, task, None, {name:"supporting evidence"}, request,
                       role="reviewer", reviewer="judge")[0]
    assert gate().count("supporting evidence") == 1
    cfg["phases"][phase]["input_exclusions"] = {"gate:judge":[name]}
    assert "supporting evidence" not in gate() and "proposed output" in gate()
