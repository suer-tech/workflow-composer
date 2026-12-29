import json
from pathlib import Path
import sys

import pytest

from test_artifact_revision import case
from test_pipeline_quality import Context
from test_ui_graph import graph_browser
from wf_composer import comparison_mutation, projects
from wf_composer.measurement_recovery import missing_tool, offer
from wf_composer.phase_quality import _verify
from wf_composer.pipeline import Engine, DecisionConflict


MISSING = [sys.executable, "-c", "import subprocess; subprocess.run(['absent-mutation-tool-1234', 'run'])"]


def fixture_files(root, weak=False):
    (root/"threshold.py").write_text("def below(a, b): return a < b\n")
    (root/"tests").mkdir()
    (root/"tests"/"test_threshold.py").write_text(
        "import unittest, threshold\nclass Case(unittest.TestCase):\n"
        "    def test_compare(self):\n"
        "        self.assertTrue(threshold.below(1,2))\n"
        "        self.assertFalse(threshold.below(3,2))\n"
        + ("" if weak else "        self.assertFalse(threshold.below(2,2))\n"))


def test_missing_literal_tool_detected_without_executing(tmp_path):
    assert missing_tool(tmp_path, MISSING) == "absent-mutation-tool-1234"
    assert missing_tool(tmp_path, [sys.executable,"-c","open('escaped','w').close()"]) is None
    assert not (tmp_path/"escaped").exists()
    ctx = Context(tmp_path)
    ctx.config["phases"]["verify"]["settings"]["checks"] = ["mutation"]
    ctx.replies.append(json.dumps(dict(argv=MISSING)))
    with pytest.raises(ValueError,match="absent-mutation"):
        _verify(ctx)
    assert not ctx.questions and not ctx.commands


def test_legacy_waiting_mutmut_error_has_actionable_diagnostic(tmp_path):
    fixture_files(tmp_path)
    step=dict(phase="verify",active_check="mutation",data={"quality_checks":{"test":{"exit_code":0,"purpose":"test"}}})
    state=dict(queue=[step],project_root=str(tmp_path),task={},
               commands=[dict(language="auto",purpose="mutation",argv=MISSING)])
    old=dict(actions=["retry","stop"],details={},prompt="Ошибка измерителя mutation. Traceback ... WinError 2")
    current=offer(state,old)
    assert current["actions"]==["retry","compare_mutations","replace_measurement","stop"]
    assert "absent-mutation-tool-1234" in current["prompt"] and "Traceback" not in current["prompt"]
    assert current["details"]["completed_checks"]==["test"]
    assert old["actions"]==["retry","stop"]
    step["pending_write"]="check:interrupted"
    assert offer(state,old)==old


@pytest.mark.parametrize("valid",[False,True])
def test_project_registration_waits_for_real_result(case,valid):
    case.enable("build","verify")
    case.cfg["phases"]["verify"]["settings"].update(post_code=False,checks=["mutation"])
    def run(**kwargs):
        if "Propose the argv" in kwargs["prompt"]:
            report='{"mutants_killed":1,"mutants_survived":0}' if valid else "no results"
            return dict(text=json.dumps(dict(argv=[sys.executable,"-c",f"print({report!r})"])),status="ok")
        return case.run_model(**kwargs)
    case.engine.runner=run
    rid=case.start(init_git=True,allow_empty_commit=True)
    pending=case.wait(rid,"waiting","register_mutation")
    assert projects.list_commands(case.store,case.project["id"])==[]
    case.decide(rid,pending,"register")
    case.wait(rid,"done" if valid else "waiting")
    assert bool(projects.list_commands(case.store,case.project["id"]))==valid


@pytest.mark.parametrize("weak", [True,False])
def test_real_operators(tmp_path, weak):
    fixture_files(tmp_path,weak)
    old = (tmp_path/"threshold.py").read_bytes()
    report = comparison_mutation.measure(tmp_path.resolve())
    assert report["metrics"]["mutants_survived"] == int(weak)
    assert report["metrics"]["mutants_killed"] == 5-int(weak)
    assert (tmp_path/"threshold.py").read_bytes() == old
    assert not list(tmp_path.rglob("__pycache__"))


def test_no_false_mutation_success_on_errors(tmp_path):
    fixture_files(tmp_path)
    (tmp_path/"tests"/"test_threshold.py").write_text("import does_not_exist_123456\n")
    with pytest.raises(ValueError,match="unittest"):
        comparison_mutation.measure(tmp_path.resolve())


def prepare(case):
    case.enable("build","verify")
    case.cfg["phases"]["verify"]["settings"].update(post_code=False,checks=["test","mutation"])
    def run(**kwargs):
        if kwargs["writable"]:
            fixture_files(Path(kwargs["workspace"]))
            case.calls.append(kwargs)
            return dict(text="Implemented",status="ok")
        return case.run_model(**kwargs)
    case.engine.runner = run
    projects.set_command(case.store,case.project["id"],"python","mutation",MISSING)
    rid = case.start(init_git=True,allow_empty_commit=True)
    waiting = case.wait(rid,"waiting","operation_failed")
    d = waiting["decision"]
    assert "absent-mutation" in d["prompt"] and "compare_mutations" in d["actions"]
    assert d["details"]["completed_checks"] == ["test"]
    return rid,waiting


@pytest.mark.parametrize("manual", [False, True])
def test_replace_without_replaying_build_or_tests(case, manual, monkeypatch):
    rid,waiting = prepare(case)
    case.engine = Engine(case.store,runner=case.run_model)
    from wf_composer import phase_quality
    original = phase_quality._run
    calls = []
    def track(root, argv, timeout=300):
        calls.append(argv)
        return original(root,argv,timeout)
    monkeypatch.setattr(phase_quality,"_run",track)
    with pytest.raises(ValueError):
        case.decide(rid,waiting,"replace_measurement",{"argv":["absent-mutation-tool-1234"]})
    with pytest.raises(ValueError):
        case.decide(rid,waiting,"replace_measurement",{"argv":[sys.executable,"--password","hidden"]})
    assert not calls
    if manual:
        # A wrapper reporting no metrics must pause again, never cause a product correction.
        case.decide(rid,waiting,"replace_measurement",{"argv":[sys.executable,"-c","print('ok')"]})
        again=case.wait(rid,"waiting","operation_failed")
        with pytest.raises(DecisionConflict):
            case.decide(rid,waiting,"compare_mutations")
        case.decide(rid,again,"replace_measurement",{"argv":[sys.executable,"-c",
            'print(\'{"mutants_killed":5,"mutants_survived":0}\')']})
    else:
        case.decide(rid,waiting,"compare_mutations")
    done=case.wait(rid,"done")
    artifact=next(a for a in done["artifacts"] if a["name"]=="verify.json")
    report=json.loads((Path(done["workspace"])/artifact["path"]).read_text("utf8"))
    assert [r["purpose"] for r in report["checks"]]==["test","mutation"]
    assert not report["observations"] and report["metrics"]["mutants_killed"]==5
    assert len(calls)==(2 if manual else 1)
    assert len([c for c in case.calls if c.get("writable")])==1
    assert projects.list_commands(case.store,case.project["id"])[0]["argv"]==MISSING


def test_snapshot_must_still_match(case):
    rid,waiting=prepare(case)
    (Path(waiting["workspace"])/"threshold.py").write_text("changed")
    with pytest.raises(ValueError):
        case.decide(rid,waiting,"compare_mutations")
    assert case.engine.state(rid)["decision"]["decision_id"]==waiting["decision"]["decision_id"]


@pytest.mark.parametrize("data", [
    {"mutants_killed":0,"mutants_survived":0}, {"mutants_killed":1,"mutants_survived":-1},
    {"metrics":{"mutants_killed":True,"mutants_survived":1}}, {"mutants_killed":1.5},
    {"mutants_killed":5,"mutants_survived":"unknown"},
])
def test_invalid_mutation_counts_fail_closed(tmp_path,data):
    ctx = Context(tmp_path)
    ctx.config["phases"]["verify"]["settings"]["checks"] = ["mutation"]
    ctx.register("mutation",f"print({json.dumps(data)!r})")
    with pytest.raises(ValueError,match="machine-readable"):
        _verify(ctx)


def test_ui_verify_recovery(graph_browser):
    from playwright.sync_api import expect
    from wf_composer.config import factory_preset
    page,app,pid,tid = graph_browser
    cfg=factory_preset("fast")
    for name,p in cfg["phases"].items():
        p["enabled"]=name in ("build","verify")
    cfg["phases"]["verify"]["settings"].update(post_code=False,checks=["test","mutation"])
    def run(**kwargs):
        if "Подготовка окружения. Ты исполнитель" in kwargs["prompt"]:
            return dict(text='{"action":"ready","reason":"Fixture environment reviewed"}', status="ok")
        if kwargs["writable"]:
            fixture_files(Path(kwargs["workspace"]))
            return dict(text="Implemented",status="ok")
        if "Verify · анализ результатов" in kwargs["prompt"]:
            return dict(text='{"route":"review","reason":"Mutations checked"}', status="ok")
        return dict(text='{"core_changed":false,"contract_changed":false}',status="ok")
    app.engine.runner=run
    projects.set_command(app.store,pid,"python","mutation",MISSING)
    rid=app.engine.start(tid,cfg,init_git=True,allow_empty_commit=True)
    page.reload()
    expect(page.locator("p").filter(has_text="Не найдена программа").first).to_be_visible(timeout=15000)
    choice=page.get_by_label("Действие",exact=True)
    choice.select_option("replace_measurement")
    page.get_by_label("Команда и аргументы").fill("invalid")
    submit=page.get_by_role("button",name="Подтвердить решение")
    submit.click()
    expect(page.get_by_text("Укажите JSON-массив строк",exact=False)).to_be_visible()
    choice.select_option("compare_mutations")
    expect(page.get_by_text("пятью альтернативами",exact=False)).to_be_visible()
    save = page.get_by_label("Сохранить замену для следующих задач")
    expect(save).not_to_be_checked()
    save.check()
    submit.click()
    expect(page.locator(".mon-meta")).to_contain_text("Завершён",timeout=18000)
    assert app.engine.state(rid)["status"]=="done"
    assert projects.list_commands(app.store,pid)[0]["argv"][-1].endswith("comparison_mutation.py")
