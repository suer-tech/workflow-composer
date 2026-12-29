import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

from wf_composer import projects
from wf_composer.config import factory_preset
from wf_composer.pipeline import Engine, DecisionConflict
from wf_composer.store import Store

class EngineTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=Store(self.root/'store.sqlite')
        self.project=projects.open_project(self.store,self.root/'repo',key='DEMO')
        self.task=projects.create_task(self.store,self.project['id'],'Implement the assigned stories.')
        self.calls=[]
        self.gates=[]
        self.engine=Engine(self.store,runner=self.run_model)
        self.cfg=factory_preset('fast')
        for p in self.cfg['phases'].values():
            p['enabled']=False

    def run_model(self,**kwargs):
        self.calls.append(kwargs.copy())
        prompt=kwargs['prompt']
        if 'Подготовка окружения. Ты исполнитель' in prompt:
            text=json.dumps(dict(action="ready",reason="Test environment reviewed"))
        elif 'Пример элемента checks' in prompt:
            specs = json.loads(next(line for line in prompt.splitlines()
                                    if line.startswith('[{"id":') and '"runner":' in line))
            text = json.dumps(dict(reason="Run the configured suite again",
                                   checks=[dict(id=s["id"], mode="full") for s in specs]))
        elif 'Assess this phase output' in prompt:
            reply=self.gates.pop(0) if self.gates else {'verdict':'pass'}
            if "Проверяемая попытка · " in prompt and reply.get("verdict") == "pass":
                rows = json.loads(prompt.rsplit("Отклонённые попытки · ",1)[-1].splitlines()[0])
                reply = dict(reply, reviewed_attempts=[row["id"] for row in rows])
                reply.setdefault("feedback", "Known regression resolved and controls pass")
            text=json.dumps(reply)
        elif "Verify · анализ результатов" in prompt:
            route = getattr(self, "verify_route", "review")
            recommendation = dict(route=route, reason="Verify fixture recommendation for " + route)
            if "Проверяемая попытка · " in prompt:
                rows = json.loads(prompt.rsplit("Отклонённые попытки · ",1)[-1].splitlines()[0])
                recommendation["reviewed_attempts"] = [row["id"] for row in rows]
            text = json.dumps(recommendation)
        elif 'Review the current story changes' in prompt or 'Review the existing project' in prompt:
            text=json.dumps({'verdict':'pass','feedback':''})
        elif 'Classify changes to DDD Core' in prompt:
            text=json.dumps({'core_changed':True,'contract_changed':False})
        elif 'Implement this story in the worktree' in prompt:
            name='second' if '"id": "B"' in prompt else 'first'
            path=Path(kwargs['workspace'])/(name+'.txt')
            path.write_text('applied' if not path.exists() else 'revision '+str(len(self.calls)))
            text='Updated '+path.name
        else:
            text='Plan revision '+str(len(self.calls))
        return dict(text=text,status='ok',session_id=kwargs['session_id'] or str(uuid4()),
                    input_tokens=8,cached_input_tokens=2,output_tokens=3)

    def enable(self,*phases):
        for p in phases:
            self.cfg['phases'][p]['enabled']=True

    def start(self,**kwargs):
        return self.engine.start(self.task['id'],self.cfg,**kwargs)

    def wait(self,rid,status,kind=None, *, timeout=30):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            s=self.engine.state(rid)
            if s['status']!='running':
                self.assertEqual(status,s['status'],s.get('decision'))
                if kind:
                    self.assertEqual(kind,s['decision']['kind'],s['decision'])
                return s
            time.sleep(.025)
        self.fail('Run timed out')

    def decide(self,rid,s,action,args=None):
        d=s['decision']
        return self.engine.decide(rid,d['decision_id'],d['revision'],action,args)

    def test_enrich_without_briefing_runs_reviewers_then_plan(self):
        self.enable("enrich", "plan")
        phase = self.cfg["phases"]["enrich"]
        phase["settings"].update(briefing=False, respondent="human")
        phase["gate"].update(mode="agent", reviewers=["judge", "security"],
                             reviewer_models={"judge": "judge-model", "security": "security-model"})
        run = self.wait(self.start(), "done")
        self.assertEqual(["judge-model", "security-model"], [call["model"] for call in self.calls[:2]])
        self.assertEqual(3, len(self.calls))
        self.assertIn("Planning engine", self.calls[2]["prompt"])
        names = {artifact["name"] for artifact in run["artifacts"]}
        self.assertIn("context_pack.md", names)
        self.assertNotIn("brief.md", names)

    def test_exact_plan_edit_is_reviewed_after_rejection_and_restart(self):
        self.enable('plan','verify','review','approve')
        gate=self.cfg['phases']['plan']['gate']
        gate.update(mode='hybrid',human_condition='on_findings',model='fallback',
                    reviewer_models={'judge':'specific'},max_retries=0)
        self.gates=[{'verdict':'reject','feedback':'Specify input'}]
        rid=self.start()
        pause=self.wait(rid,'waiting','attempt_limit')
        self.assertIn('Plan revision',pause['decision']['details']['text'])
        self.assertEqual('Specify input',pause['decision']['details']['feedback'])
        self.engine=Engine(self.store,runner=self.run_model)
        self.decide(rid,pause,'edit_review',{'text':'Final exact document'})
        gate=self.wait(rid,'waiting','gate')
        self.assertEqual('Final exact document',gate['decision']['details']['result']['text'])
        self.assertEqual('specific',self.calls[-1]['model'])
        self.assertIn('Final exact document',self.calls[-1]['prompt'])
        self.decide(rid,gate,'accept')
        state=self.wait(rid,'done')
        self.assertEqual('done',self.decide(rid,gate,'accept')['status'])
        with self.assertRaises(DecisionConflict):
            self.decide(rid,gate,'reject')
        report=next(a for a in state['artifacts'] if a['name']=='summary_report.md')
        self.assertTrue((Path(state['workspace'])/report['path']).is_file())
        phases=[e['phase'] for e in self.engine.events(rid) if e['kind']=='phase_started']
        self.assertEqual(['plan','plan','review','review','complete'],phases)
        self.assertIn('Final exact document', self.calls[-1]['prompt'])
        with closing(self.store.connect()) as db:
            rows=db.execute('SELECT role,agent,input_tokens FROM calls ORDER BY rowid').fetchall()
        self.assertEqual([('executor','executor',8),('reviewer','judge',8),('reviewer','judge',8),
                          ('reviewer','correctness',8),('reviewer','correctness',8)],list(map(tuple,rows)))

    def test_approval_handoff_without_owner_text_survives_restart(self):
        self.enable("build","approve")
        self.cfg["phases"]["approve"]["gate"].update(mode="hybrid",reviewers=["judge"])
        self.gates=[dict(verdict="reject",feedback="Fix the return path",issues=["Check the cached branch"]),
                    dict(verdict="pass",feedback="Cache fixed")]
        rid=self.start(init_git=True,allow_empty_commit=True)
        first=self.wait(rid,"waiting","approve")
        self.engine=Engine(self.store,runner=self.run_model)
        self.decide(rid,first,"rework",{"phase":"build","feedback":""})
        second=self.wait(rid,"waiting","approve")
        builds=[c["prompt"] for c in self.calls if c["writable"]]
        self.assertEqual(len(builds),2)
        self.assertIn("Fix the return path",builds[1])
        self.assertIn("Check the cached branch",builds[1])
        judges=[c["prompt"] for c in self.calls if "Assess this phase output" in c["prompt"]]
        self.assertEqual(len(judges),2)
        self.assertIn("implementation.md",judges[0])
        self.assertIn("approval.json",[r["name"] for r in second["artifacts"]])
        self.decide(rid,second,"accept")
        self.wait(rid,"done")

    def test_two_stories_one_worktree_isolated_sessions_and_selective_rework(self):
        self.enable('build','verify','review','approve')
        self.cfg['phases']['verify']['settings'].update(checks=['test'],post_code=False)
        self.cfg['phases']['review']['settings'].update(roles=['correctness'],clean_runs_required=2)
        (Path(self.project['path'])/'.wf-composer'/'context_pack.md').write_text('Shared team rule')
        cmd=dict(language='python',purpose='test',argv=[sys.executable,'-c',"from pathlib import Path; assert Path('first.txt').exists()"])
        rid=self.start(stories=[dict(id='A',title='first'),dict(id='B',title='second')],commands=[cmd],
                       init_git=True,allow_empty_commit=True)
        s=self.wait(rid,'waiting','approve')
        self.assertEqual(['A','B'],s['decision']['details']['stories'])
        with self.assertRaises(ValueError):
            self.decide(rid,s,'rework',{'phase':'architect','story_ids':['B']})
        self.decide(rid,s,'rework',{'phase':'build','story_ids':['B'],'feedback':'Recheck B'})
        again=self.wait(rid,'waiting','approve')
        self.decide(rid,again,'accept')
        s=self.wait(rid,'done')
        events=[(e['phase'],e['story_id']) for e in self.engine.events(rid) if e['kind']=='phase_started']
        self.assertEqual([('build','A'),('verify','A'),('review','A'),('review','A'),
                          ('build','B'),('verify','B'),('review','B'),('review','B'),('approve',None),
                          ('build','B'),('verify','B'),('review','B'),('review','B'),('approve',None),('complete',None)],events)
        with closing(self.store.connect()) as db:
            pairs=[tuple(r) for r in db.execute("SELECT DISTINCT story_id,session_id FROM calls WHERE role='executor' AND phase='build'")]
        self.assertEqual(3,len(pairs))
        self.assertEqual(3,len({sid for _, sid in pairs}))
        self.assertEqual(2,sum(story == "B" for story, _ in pairs))
        self.assertTrue((Path(s['workspace'])/'second.txt').exists())
        self.assertNotEqual(Path(self.project['path']),Path(s['workspace']))

    def test_retry_invalid_verdict_does_not_repeat_plan_execution(self):
        self.enable('plan')
        self.cfg['phases']['plan']['gate']['mode']='agent'
        self.gates=[{}, {'verdict':'pass'}]
        rid=self.start()
        pause=self.wait(rid,'waiting','operation_failed')
        self.decide(rid,pause,'retry')
        self.wait(rid,'done')
        self.assertEqual(3,len(self.calls))

    def test_human_gate_retries_with_feedback(self):
        self.enable('plan')
        self.cfg['phases']['plan']['gate']['mode']='human'
        rid=self.start()
        pause=self.wait(rid,'waiting','gate')
        self.decide(rid,pause,'reject',{'feedback':'Add empty-input case'})
        pause=self.wait(rid,'waiting','gate')
        self.assertEqual(pause["map_progress"]["return_from"], "plan")
        self.assertIn('Add empty-input case',self.calls[-1]['prompt'])
        self.decide(rid,pause,'accept')
        self.wait(rid,'done')

    def test_concurrent_build_requests_allocate_only_one_worktree(self):
        self.enable("build")
        self.cfg["phases"]["build"]["gate"]["mode"] = "human"
        def launch():
            try:
                return self.start(init_git=True, allow_empty_commit=True)
            except DecisionConflict:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = list(pool.map(lambda _: launch(), range(2)))
        self.assertEqual(ids.count(None), 1)
        rid = next(value for value in ids if value)
        self.wait(rid, "waiting", "gate")
        with closing(self.store.connect()) as db:
            bindings = db.execute("SELECT run_id FROM task_worktrees WHERE task_id=?",
                                  (self.task["id"],)).fetchall()
        self.assertEqual([r[0] for r in bindings], [rid])

    def test_worker_closes_sqlite_after_done_without_reopening_it(self):
        from wf_composer.engine_storage import record
        worker = []
        reopened = []
        connect = self.store.connect
        def watch_record(db, rid, state, kind, *args):
            record(db, rid, state, kind, *args)
            if kind == "done":
                worker.append(threading.current_thread())
        def watch_connect():
            if threading.current_thread() in worker:
                reopened.append(True)
            return connect()
        with patch("wf_composer.pipeline.record", watch_record), patch.object(self.store, "connect", watch_connect):
            self.wait(self.start(), "done")
            worker[0].join(3)
            self.assertFalse(worker[0].is_alive())
        self.assertFalse(reopened)

    def test_map_keeps_failed_check_out_of_passed_steps(self):
        from wf_composer.pipeline import _map_progress
        checks = {"a": dict(purpose="test",exit_code=0), "b": dict(purpose="test",exit_code=1),
                  "c": dict(purpose="lint",exit_code=0)}
        step = dict(phase="verify", active_check="coverage", data={"quality_checks":checks})
        self.assertEqual(_map_progress({"queue":[step]})["failed_checks"], ["test"])
        self.assertEqual(_map_progress({"queue":[]})["failed_checks"], [])

    def test_map_marks_only_the_first_return_step_for_each_story(self):
        from wf_composer.pipeline import _map_progress, _return_steps, item
        phases = ["plan", "build", "verify", "review", "approve"]
        queue = _return_steps(phases, "A", "build", "verify", "Fix") + _return_steps(
            phases, "B", "plan", "approve", "") + [item("review","C")]
        state = dict(queue=queue)
        self.assertEqual(_map_progress(state)["returns"], {"A":"verify", "B":"approve"})
        self.assertEqual(_map_progress(state)["return_from"], "verify")
        queue.pop(0)
        self.assertIsNone(_map_progress(state)["return_from"])
        self.assertEqual(_map_progress(state)["returns"], {"B":"approve"})
        self.assertEqual(_map_progress(state)["upcoming"], {"A":"verify","B":"plan","C":"review"})

    def test_correction_allowance_counts_only_return_visits(self):
        from wf_composer.analytics import AnalyticsService
        self.enable("build", "verify")
        self.verify_route = "build"
        self.cfg["phases"]["build"]["settings"]["max_corrections"] = 10
        self.cfg["phases"]["verify"]["settings"].update(checks=["lint"], post_code=False)
        cmd = dict(language="python", purpose="lint", argv=[sys.executable, "-c", "raise SystemExit(1)"])
        rid = self.start(init_git=True, allow_empty_commit=True, commands=[cmd])
        first = self.wait(rid, "waiting", "correction_limit", timeout=120)
        self.assertEqual(first["corrections_left"], 0)
        self.assertEqual(first["decision"]["actions"], ["extend"])
        self.assertEqual(first["decision"]["details"]["default_attempts"], 10)
        def corrections():
            return sum(e["kind"] == "phase_started" and e["phase"] == "build" and
                       bool(e["payload"].get("feedback")) for e in self.engine.events(rid))
        self.assertEqual(corrections(), 10)
        self.decide(rid, first, "extend", {"attempts": 3})
        second = self.wait(rid, "waiting", "correction_limit")
        self.assertEqual(corrections(), 13)
        self.assertEqual(second["corrections_left"], 0)
        summary = AnalyticsService(self.store).summary(run_id=rid, include_returns=True)
        self.assertEqual(summary["returns"], {"verify": 13, "review": 0, "approve": 0})
        self.assertEqual(second["decision"]["details"]["default_attempts"], 10)

    def test_architect_hybrid_gate_requests_human_only_for_findings(self):
        self.enable("architect")
        gate = self.cfg["phases"]["architect"]["gate"]
        gate.update(mode="hybrid", human_condition="on_findings")
        self.gates = [{"verdict": "pass", "findings": False}]
        self.wait(self.start(), "done")
        self.gates = [{"verdict": "pass", "findings": True}]
        rid = self.start()
        self.decide(rid, self.wait(rid, "waiting", "gate"), "accept")
        self.wait(rid, "done")

    def test_named_review_and_gate_instructions_use_launch_versions(self):
        from wf_composer.settings import SettingsService
        settings = SettingsService(self.store)
        project = self.project["id"]
        self.enable("build", "review")
        self.cfg["phases"]["build"]["gate"]["mode"] = "human"
        review = self.cfg["phases"]["review"]
        review["settings"].update(roles=["correctness", "security"], clean_runs_required=1)
        review["gate"].update(mode="agent", reviewers=["judge", "second"])
        for role, text in [("reviewer", "COMMON-V1"), ("reviewer:correctness", "CORRECT-V1"),
                           ("reviewer:security", "SECURE-V1"), ("reviewer:judge", "JUDGE-V1")]:
            settings.save_prompt(project, "review", role, text)
        rid = self.start(init_git=True, allow_empty_commit=True)
        pause = self.wait(rid, "waiting", "gate")
        settings.save_prompt(project, "review", "reviewer:judge", "JUDGE-V2")
        self.decide(rid, pause, "accept")
        self.wait(rid, "done")
        prompts = [call["prompt"].splitlines()[0] for call in self.calls]
        self.assertEqual(prompts[-4:], ["CORRECT-V1", "SECURE-V1", "JUDGE-V1", "COMMON-V1"])
        with closing(self.store.connect()) as db:
            agents = db.execute("SELECT agent FROM calls WHERE run_id=? AND role='reviewer' ORDER BY rowid",
                                (rid,)).fetchall()
        self.assertEqual([row[0] for row in agents], ["correctness", "security", "judge", "second"])
