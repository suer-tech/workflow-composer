"""Exercise the same project and saved workflow as the manual comparison run."""
import json
from pathlib import Path
import subprocess
import sys

from examples.setup_comparison import prepare, workflow
from test_artifact_revision import case, calls
from wf_composer.config import PHASES, effective_phases
from wf_composer.settings import SettingsService


def test_comparison_through_all_phases(case):
    case.project,case.task = prepare(case.root/"example", case.store)
    case.cfg = SettingsService(case.store).get_workflow(case.task["id"])
    assert case.cfg == workflow()
    assert effective_phases(case.cfg) == list(PHASES)

    def simulate(**kw):
        root=Path(kw["workspace"])
        prompt=kw["prompt"]
        if "Verify · анализ результатов" in prompt:
            return dict(text=json.dumps(dict(route="review",reason="Boundary checks passed")),status="ok")
        if "Assess this phase output" in prompt or "Review the current story changes" in prompt:
            assert not kw["writable"]
            text=json.dumps(dict(verdict="pass",feedback="OK",scope=[]))
        elif "Decompose the following task" in prompt:
            text=json.dumps([dict(id="E1",title="Compare",description="Threshold",stories=[
                dict(id="S1",title="is_below",description="Compare 9,10,11 with 10",
                     depends_on=[],requires_approval=False)])])
        elif "Design tests for the story" in prompt:
            text="flowchart TD\nA -->|below| B\nA -->|equal| C\nA -->|above| D"
        elif "Write runnable tests" in prompt:
            assert kw["writable"]
            (root/"tests").mkdir()
            (root/"tests/test_threshold.py").write_text(
                "import unittest\nfrom threshold import is_below\n"
                "class ThresholdTest(unittest.TestCase):\n"
                "    def test_limit(self):\n"
                "        for n, result in [(9,True),(10,False),(11,False)]:\n"
                "            with self.subTest(n=n):\n"
                "                self.assertIs(is_below(n,10),result)\n")
            red=subprocess.run([sys.executable,"-B","-m","unittest","discover","-s","tests"],
                               cwd=root,capture_output=True,text=True,timeout=15)
            assert red.returncode==1 and "failures=2" in red.stderr
            text="Three boundary cases"
        elif "Implement this story" in prompt:
            assert kw["writable"]
            path=root/"threshold.py"
            path.write_bytes(path.read_bytes().replace(b" > ",b" < "))
            text='{"status":"implemented","summary":"Corrected comparison"}'
        elif "Classify changes" in prompt:
            text='{"core_changed":false,"contract_changed":false}'
        else:
            assert not kw["writable"]
            text="Compare 9, 10 and 11 with the threshold 10."
        return dict(text=text,status="ok")

    case.engine.runner=simulate
    rid=case.start()
    first=case.wait(rid,"waiting","hierarchy")
    case.decide(rid,first,"accept")
    last=case.wait(rid,"waiting","approve",timeout=60)
    art=next(a for a in last["artifacts"] if a["name"]=="verify.json")
    verified=json.loads((Path(last["workspace"])/art["path"]).read_text("utf8"))
    check,=verified["checks"]
    log = (Path(last["workspace"]) / check["output"]["path"]).read_text("utf8")
    assert check["exit_code"]==0 and "Ran 1 test" in log
    assert calls(case,rid)==["research","gate","architect","plan","gate","decomposition",
                            "scope_hierarchy","cfg","scope_graph","tests","gate",
                            "build","classification","gate","verify_analysis","review"]
    case.decide(rid,last,"accept")
    case.wait(rid,"done")
    assert [e["phase"] for e in case.engine.events(rid) if e["kind"]=="phase_started"]==[*PHASES,"complete"]
    assert " > " in (case.root/"example/threshold.py").read_text()
