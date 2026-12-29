"""Exercise the same frozen snapshots, commands and evidence used in Verify."""
import json
from types import SimpleNamespace
import subprocess
import sys

import pytest

from wf_composer import change_impact, impact_scope, phase_quality


def git(root, *args):
    return subprocess.check_output(["git","-C",str(root),*args], text=True).strip()


@pytest.fixture
def case(tmp_path):
    root = tmp_path.resolve()
    git(root, "init", "-b", "main")
    for path, code in {
        "svc/__init__.py":"",
        "svc/lib.py":"def lib(): return 1\n",
        "svc/model.py":"from .lib import lib\ndef value(): return lib()\n",
        "svc/api.py":"from .model import value\n",
        "tests/test_service.py":"from svc.api import value\ndef test_value(): assert value() == 2\n",
        "tests/test_lib.py":"from svc.lib import lib\ndef test_lib(): assert lib() == 1\n",
        "tests/test_other.py":"def test_other(): assert False\n",
        "web/lib.ts":"export const a=1;",
        "web/ui.ts":"export {a} from './lib';",
        "web/ui.test.ts":"import {a} from './ui.js';",
        "pytest.ini":"[pytest]\n",
    }.items():
        (root/path).parent.mkdir(exist_ok=True, parents=True)
        (root/path).write_text(code, encoding="utf-8")
    git(root, "add", ".")
    git(root, "-c","user.name=Tests","-c","user.email=t@example.org","commit","-m","base")
    (root/"svc/model.py").write_text("from .lib import lib\ndef value(): return lib()+1\n", encoding="utf-8")
    (root/"tests/test_new.py").write_text("from svc.model import value\ndef test_new(): assert value()==2\n")
    git(root,"add",".")
    snap = dict(tree=git(root,"write-tree"), head=git(root,"rev-parse","HEAD"))
    files = {}
    settings = dict(checks=["test","lint"], language="auto", post_code=False)
    agent = dict(reason="Changed value reaches api and uses lib", checks=[
        dict(id="test:1", mode="files", files=["tests/test_new.py","tests/test_service.py","tests/test_lib.py"]),
        dict(id="lint:1",mode="files", files=["svc/model.py","tests/test_new.py","svc/api.py"])])
    calls = []
    def call(prompt, stage):
        assert "svc/api.py" in prompt and "test_service.py" in prompt and stage == "verify_scope"
        calls.append(stage)
        return json.dumps(agent)
    def artifact(name, text):
        files[name] = text
        return name
    return SimpleNamespace(workspace=root, data={}, state=dict(phases=["build","verify"], snapshot=snap),
                           item={}, config={"phases":{"verify":{"settings":settings}}},
                           commands=[], sid="S", check_workspace=lambda **kw:None, checkpoint=lambda *a:None,
                           call=call, calls=calls, agent=agent, artifact=artifact, files=files, settings=settings)


def test_scoped_run_uses_real_pytest_and_replays_without_expansion(case, monkeypatch):
    monkeypatch.setattr(phase_quality, "_python_tool", lambda *a:sys.executable)
    monkeypatch.setattr(phase_quality.environment_setup, "interpreter",lambda *a:None)
    run = phase_quality._run
    captured = []
    def execute(folder, argv, timeout):
        captured.append(argv)
        if "ruff" in argv:
            assert argv[-4:] == ["--","svc/model.py","tests/test_new.py","svc/api.py"]
            return dict(argv=argv,exit_code=0,output="",error="",truncated=False)
        return run(folder,argv,timeout)
    monkeypatch.setattr(phase_quality,"_run",execute)
    result = phase_quality._verify(case)
    assert case.calls == ["verify_scope"]
    assert "3 passed" in result["checks"][0]["output"]
    assert "tests/test_other.py" not in captured[0]
    assert result["checks"][0]["scope"]["agent"]
    assert json.loads(case.files["check-scope.json"])["reason"] == case.agent["reason"]
    phase_quality._verify(case)
    assert len(captured)==2 and len(case.calls)==1
    case.state["snapshot"] = dict(case.state["snapshot"], tree="changed")
    with pytest.raises(ValueError,match="Изменились"):
        phase_quality._verify(case)


def test_graph_handles_transitive_calls_reexports_and_deletion(case):
    (case.workspace/"web/lib.ts").unlink()
    (case.workspace/"svc/model.py").write_text("def value(): return 2\n")
    git(case.workspace,"add",".")
    case.state["snapshot"]["tree"] = git(case.workspace,"write-tree")
    impact,_=change_impact.inspect(case)
    assert "svc/lib.py" in impact["imports"]["svc/model.py"]
    assert "web/ui.test.ts" in impact["consumer_tests"]
    assert "tests/test_service.py" in impact["consumer_tests"]
    assert "tests/test_lib.py" in impact["provider_tests"]
    assert impact["test_function_counts"]["tests/test_lib.py"] == 1
    assert json.loads(case.files["impact.json"])["test_functions"]["tests/test_service.py"] == ["test_value"]
    assert "tests/test_other.py" not in str(impact)
    assert any(e["before"] and not e["after"] for e in json.loads(case.files["impact.json"])["edges"])


@pytest.mark.parametrize("names", [[],["--version"],["../test_out.py"],["tests/test_service.py"],
                                 ["tests/test_new.py","svc/model.py"],["tests/test_new.py","tests/test_absent.py"]])
def test_bad_files_or_omitted_new_tests_never_run_a_fallback_suite(case,names):
    case.agent["checks"][0]["files"] = names
    with pytest.raises(ValueError):
        impact_scope.prepare(case,case.settings)
    assert "impact_scope" not in case.data


def test_explicit_full_same_evidence_and_respect_operator_scope(case):
    case.agent["checks"][0].update(mode="full",files=[])
    impact_scope.prepare(case,case.settings)
    assert case.data["impact_scope"]["checks"][0]["mode"]=="full"
    case.item["verify_scope"]=dict(project=".")
    case.data.clear()
    impact_scope.prepare(case,case.settings)
    assert not case.data and len(case.calls)==1


def test_select_existing_functions_only_and_keep_parameters(case):
    case.agent["checks"][0]["files"] = ["tests/test_new.py","tests/test_service.py::test_value"]
    impact_scope.prepare(case,case.settings)
    spec=case.data["impact_scope"]["checks"][0]
    assert impact_scope.argv_for(spec,["python","-m","pytest"])[-1].endswith("::test_value")
    for bad in ["missing","test_unknown","test_value[0]","-q","test_x::test_value","test_value::"]:
        with pytest.raises(ValueError):
            impact_scope.validate_selection(case.workspace,spec,["tests/test_service.py::"+bad])


def test_invalid_selection_is_corrected_by_the_executor_before_execution(case):
    calls = []
    def select(prompt, stage):
        calls.append(stage)
        if len(calls)==1:
            return '{"checks":[],"reason":"incomplete"}'
        assert "Предыдущий выбор не выполнен" in prompt
        return json.dumps(case.agent)
    case.call=select
    impact_scope.prepare(case,case.settings)
    assert calls == ["verify_scope"]*2
    assert case.data["impact_scope"]["reason"] == case.agent["reason"]


def test_unchanged_project_can_be_excluded_but_never_all_or_the_changed_one(case):
    spec,lint=impact_scope._candidates(case,case.settings)
    spec["required"]=["tests/test_new.py"]
    other=dict(spec,id="test:2",project="sibling",required=[])
    answer=dict(checks=[dict(id="test:1",mode="files",files=["tests/test_new.py"]),
                        dict(id="test:2",mode="unrelated")],reason="Independent commands")
    tracked={"tests/test_new.py"}
    assert impact_scope._validate(case,[spec,other],answer,tracked)["checks"][1]["mode"]=="unrelated"
    answer["checks"][0]=dict(id="test:1",mode="unrelated")
    with pytest.raises(ValueError):
        impact_scope._validate(case,[spec,other],answer,tracked)
    spec["required"]=[]
    with pytest.raises(ValueError):
        impact_scope._validate(case,[spec,other],answer,tracked)


def test_js_and_go_use_existing_commands_only(case):
    item=dict(language="javascript", purpose="test",detected="package.json · vitest",
              argv=["npm","exec","--offline","--yes=false","--","vitest","run"])
    spec=impact_scope.specification(case,item,"test:1")
    names=impact_scope.validate_selection(case.workspace,spec,["web/ui.test.ts"])
    assert impact_scope.argv_for(dict(spec,mode="files",files=names),item["argv"])==item["argv"]+names
    with pytest.raises(ValueError):
        impact_scope.validate_selection(case.workspace,spec,["web/ui.ts"])
    go=dict(language="go",purpose="test",detected="go.mod",argv=["go","test","./..."])
    spec=impact_scope.specification(case,go,"test:1")
    assert impact_scope.argv_for(dict(spec,mode="files",files=["pkg/a.go","pkg/a_test.go"]),go["argv"])==["go","test","./pkg"]
