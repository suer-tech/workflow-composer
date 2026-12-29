"""Verify overlays measured transitions on the one graph that Review receives."""
import json
import sys

import pytest

from test_ocr_verify_scope import IGNORED, NODE, OTHER, PROJECT, freeze, ocr
from wf_composer import approval_evidence, ocr_proof, phase_quality, story_map, verify_evidence, verify_routing
from wf_composer.model_context import compose
from test_ocr_prompts import ocr_profile


ORIGINAL = "flowchart TD\nA -->|yes| B"
GRAPH = ORIGINAL + "\nA -->|no| C"


def test_from_git_changes_through_pytest_to_one_reviewed_map(ocr, monkeypatch):
    pytest.importorskip("coverage")
    ctx, request = ocr
    folder = ctx.workspace / PROJECT
    (folder / "src/ocr_platform/old.py").unlink()
    freeze(ctx, request)
    ctx.sid, ctx.task, ctx.story = "S", {"id": "T"}, {"id": "S"}
    ctx.item.update(id="attempt", phase="verify")
    ctx.state.update(results=[], phases=["build", "verify", "review"])
    ctx.config["phases"]["verify"]["settings"].update(update_map=True, post_code=False, checks=["test"])
    paths = {}
    ctx.paths = lambda: paths
    ctx.safe_path = lambda path: ctx.workspace / path
    ctx.read = lambda name: ctx.safe_path(paths[name]).read_text("utf8") if name in paths else ""

    def store(name, text):
        path = ctx.workspace / "artifacts" / ctx.item["id"] / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf8")
        paths[name] = path.relative_to(ctx.workspace).as_posix()
        return paths[name]

    ctx.artifact = store
    store("test_paths.md", ORIGINAL)

    def call(prompt, stage, **kwargs):
        if stage == "update_map":
            assert ORIGINAL in prompt
            return GRAPH
        assert stage == "verify_analysis"
        assert "branch_links" in prompt and "old.py" in prompt
        return json.dumps(dict(route="review", reason="Both paths checked.",
                               branch_links={"C1": "A>B", "C2": "A>C", "B1": None}))

    ctx.call = call
    monkeypatch.setattr(phase_quality.impact_scope, "prepare", lambda *_: None)

    def check(ctx, *args):
        assert ctx.read("test_paths.md") == GRAPH
        argv = [sys.executable, "-m", "pytest", "-q", "--ignore=" + IGNORED, NODE, OTHER]
        result = ocr_proof.execute(ctx, folder, argv, phase_quality._run, 45)
        assert result["exit_code"] == 0, result
        return [dict(result, purpose="test")]

    monkeypatch.setattr(phase_quality, "_execute_check", check)
    measured = phase_quality.execute_quality(ctx, "Verify")
    proof = measured["branch_report"]
    assert proof["base_ranges"]["src/ocr_platform/old.py"] == [[1, 1]]
    assert proof["map_sha256"] == story_map.digest(GRAPH)
    result = verify_routing.analyze(ctx, measured)
    text = ctx.read("test_paths.md")
    assert story_map.graph_only(text) == GRAPH
    assert "A>B · C1" in text and "A>C · C2" in text and NODE in text
    assert "без привязки · B1" in text
    assert not list(ctx.workspace.rglob("branches.json"))
    assert result["decision"]["route"] == "review"
    report = json.loads(ctx.read("verify.json"))
    assert report["branch_map"] == result["branch_map"]
    assert report["branch_map"]["sha256"] == story_map.digest(text)
    assert report["branch_map"]["path"] == paths["test_paths.md"]
    verify_evidence.validate_links(ctx, report)
    verify_evidence.validate_links(ctx, verify_routing.compact(result))
    assert story_map.publish(ctx, result, {"route": "human"})["branch_map"] == report["branch_map"]
    assert verify_routing.analyze(ctx, measured)["branch_map"] == result["branch_map"]
    assert ctx.read("test_paths.md") == text
    snapshot = ctx.state["snapshot"]
    ctx.state["snapshot"] = dict(snapshot, tree="another")
    with pytest.raises(ValueError, match="версии кода"):
        story_map.check_binding(ctx, result)
    ctx.state["snapshot"] = snapshot
    store("test_paths.md", ORIGINAL)
    with pytest.raises(ValueError, match="карте Story"):
        story_map.check_binding(ctx, result)
    with pytest.raises(ValueError, match="test_paths.md"):
        verify_evidence.validate_links(ctx, report)


def test_only_measured_passing_tests_and_explicit_unique_links_are_attached():
    proof = dict(base="base", tree="tree", pytest_exit=1, passed=["bad", "skip"],
                 failed=["bad"], skipped=["skip"],
                 evidence=[dict(file="src/example.py", arc=[1, 2], tests=["bad", "skip"])])
    graph = "flowchart TD; A --> B"
    text, gaps = story_map.annotate(graph, proof, {"C1": "A>B"})
    assert not gaps and "A>B · C1" in text and "нет подтверждения" in text
    assert phase_quality._test_graph(text) == graph
    for changed, link in [(graph, "B>A"), (graph, None), (graph + "\nA --> B", "A>B")]:
        text, gaps = story_map.annotate(changed, proof, {"C1": link})
        assert gaps == ["C1"] and "без привязки · C1" in text
        assert story_map.graph_only(text) == changed


def test_approval_exposes_only_the_current_story_map():
    from types import SimpleNamespace
    files = {"test_paths.md": "V/test_paths.md", "verify.json": "V/verify.json"}
    evidence = {"branch_map": {"artifact": "test_paths.md", "path": files["test_paths.md"]}}
    rows = [dict(phase=phase, attempt_id=attempt, story_id="S", outcome="accepted", result=result)
            for phase, attempt, result in (("test_first", "T", {"test_paths.md": ORIGINAL}),
                                            ("verify", "V", {"evidence": evidence}))]
    ctx = SimpleNamespace(phase="approve", sid=None, state={"results": rows, "artifacts": {"S": files}})
    prompt = approval_evidence.compact(ctx, {"results": rows})
    assert "test_paths.md" not in prompt["results"][0]["result"]
    link = prompt["results"][1]["result"]["branch_map"]
    aliases = approval_evidence.aliases(ctx)
    assert aliases[link["artifact"]] == files["test_paths.md"]
    assert list(aliases.values()).count(files["test_paths.md"]) == 1


def test_ocr_map_rules_follow_the_actual_settings_in_all_roles():
    cfg = ocr_profile()["config"]
    phases = cfg["phases"]
    phases["test_first"]["enabled"] = phases["verify"]["enabled"] = True
    phases["test_first"]["settings"]["cfg"] = True
    phases["verify"]["settings"]["update_map"] = True

    def request(phase, role=None):
        return compose(cfg, {}, phase, {"prompt": "incident", "ocr_run_id": "run"}, {"id": "S"},
                       {"test_paths.md": GRAPH}, "Work", role="reviewer" if role else "executor",
                       reviewer=role, stage="verify_analysis" if phase == "verify" else None)[0]

    for phase in ("test_first", "build", "verify", "review"):
        for role in (None, "judge", "test_completeness"):
            prompt = request(phase, role)
            assert prompt.count("одна карта ветвлений") == 1
            assert "заменяет отдельный branches.json" in prompt
            if phase != "test_first":
                assert prompt.count(GRAPH) == 1
    phases["verify"]["settings"]["update_map"] = False
    assert GRAPH in request("review") and "Достройка отключена" in request("verify")
    phases["test_first"]["settings"]["cfg"] = False
    assert GRAPH not in request("review") and "одна карта ветвлений" not in request("verify")
