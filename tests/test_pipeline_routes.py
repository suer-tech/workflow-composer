import json
import subprocess
import sys
import unittest
from pathlib import Path

import test_pipeline_engine as engine_tests


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.case = engine_tests.EngineTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def test_project_review_reports_findings_without_git_or_story_corrections(self):
        from wf_composer.project_workspace import project_workspace
        c = self.case
        c.enable('review', 'verify', 'approve')
        c.cfg['completion']['auto_commit'] = True
        c.cfg['phases']['review']['settings'].update(trigger='pre_commit', clean_runs_required=3)
        c.cfg['phases']['build']['settings']['max_corrections'] = 0
        root = Path(c.project['path'])
        source = root / 'app.py'
        source.write_text('def first(xs): return xs[0]\n')
        note = 'app.py:1 — empty input crashes'

        def runner(**request):
            c.calls.append(request)
            return dict(status='ok', text=json.dumps({'verdict':'reject', 'feedback':note}))

        c.engine.runner = runner
        run = c.start(stories=[dict(id='A', title='first'), dict(id='B', title='second')],
                      init_git=True, allow_empty_commit=True, merge=True)
        state = c.wait(run, 'done')
        self.assertEqual(len(c.calls), 1)
        self.assertFalse(c.calls[0]['writable'])
        self.assertEqual(c.calls[0]['workspace'], root)
        self.assertIn('Review the existing project as correctness', c.calls[0]['prompt'])
        self.assertNotIn('Current story:', c.calls[0]['prompt'])
        self.assertFalse((root / '.git').exists())
        self.assertEqual(source.read_text(), 'def first(xs): return xs[0]\n')
        self.assertEqual(state['worktree_count'], 0)
        self.assertEqual(state['delivery'], dict(status='disabled', commit=None, merged=False))
        events = c.engine.events(run)
        self.assertFalse(any(e['kind'].startswith('pre_commit_') for e in events))
        self.assertEqual([(e['phase'],e['story_id']) for e in events if e['kind']=='phase_started'],
                         [('review',None),('complete',None)])
        files = {a['name']:(root / a['path']).read_text('utf-8') for a in state['artifacts']}
        self.assertEqual(set(files), {'summary_report.md','review.json'})
        self.assertEqual(json.loads(files['review.json'])['verdict'], 'reject')
        self.assertIn(note, files['summary_report.md'])
        overview, = project_workspace(c.store, c.project['id'])
        self.assertTrue(overview['project_review'])
        self.assertFalse(overview['planning_only'])
        self.assertEqual(overview['story_phases'], {'A':'backlog','B':'backlog'})

    def test_project_review_keeps_previous_story_progress(self):
        from wf_composer.config import factory_preset
        from wf_composer.project_workspace import project_workspace
        c = self.case
        c.enable('build')
        (Path(c.project['path']) / '.wf-composer' / 'context_pack.md').write_text('Shared')
        stories = [dict(id='A', title='first'),dict(id='B', title='second')]
        c.wait(c.start(stories=stories, init_git=True, allow_empty_commit=True), 'done')
        c.cfg = factory_preset('review')
        for _ in range(2):
            run = c.start(stories=stories + [dict(id='C', title='new')])
            c.wait(run,'done')
            task, = project_workspace(c.store, c.project['id'])
            self.assertEqual(task['run_id'], run)
            self.assertEqual(task['story_phases'], {'A':'done','B':'done'})
            self.assertEqual(task['progress_sum'], 200)

    def test_manual_project_review_honors_gate_and_clean_rounds_without_build(self):
        c = self.case
        c.enable('review')
        review = c.cfg['phases']['review']
        review['settings'].update(trigger='manual', clean_runs_required=2)
        review['gate'].update(mode='agent', reviewers=['judge'], max_retries=1)
        c.gates = [{'verdict':'reject','feedback':'Check again'}, {'verdict':'pass'}, {'verdict':'pass'}]
        run = c.start()
        choice = c.wait(run, 'waiting', 'offer_review')
        self.assertFalse(c.calls)
        c.decide(run, choice, 'review')
        self.assertEqual(c.wait(run, 'done')['stories'], [])
        self.assertEqual(len(c.calls), 6)
        self.assertTrue(all(not call['writable'] for call in c.calls))
        self.assertIn('Check again', c.calls[2]['prompt'])
        self.assertEqual([e['phase'] for e in c.engine.events(run) if e['kind']=='phase_started'],
                         ['review', 'review', 'review', 'complete'])
        run = c.start()
        c.decide(run, c.wait(run,'waiting','offer_review'), 'skip')
        self.assertEqual([a['name'] for a in c.wait(run,'done')['artifacts']], ['summary_report.md'])
        self.assertEqual(len(c.calls), 6)

    def test_project_review_after_decomposition_keeps_task_context(self):
        c = self.case
        c.enable('enrich','plan','review')
        c.cfg['phases']['enrich']['settings']['briefing'] = False
        c.cfg['phases']['plan']['settings']['decomposition_mode'] = 'manual'
        c.cfg['phases']['review']['settings']['clean_runs_required'] = 1
        root = Path(c.project['path'])
        (root / '.wf-composer' / 'glossary.md').write_text('Read-only project terminology')
        run = c.start()
        pause = c.wait(run,'waiting','manual_hierarchy')
        tree = [{'id':'E','title':'Example','stories':[{'id':i,'title':i} for i in ('A','B')]}]
        c.decide(run, pause, 'accept', {'epics':tree, 'hierarchy_revision':0})
        c.wait(run, 'done')
        self.assertEqual(len(c.calls), 2)
        self.assertIn('Read-only project terminology', c.calls[-1]['prompt'])
        self.assertIn('Plan revision 1', c.calls[-1]['prompt'])
        self.assertIn('Review the existing project', c.calls[-1]['prompt'])

    def check_review_route(self, trigger, answer, approve):
        c = self.case
        c.enable('build', 'verify', 'review')
        if approve:
            c.enable('approve')
        c.cfg['phases']['verify']['settings'].update(checks=['test'], post_code=False)
        c.cfg['phases']['review']['settings'].update(trigger=trigger, clean_runs_required=2)
        c.cfg['completion']['auto_commit'] = False
        (Path(c.project['path']) / '.wf-composer' / 'context_pack.md').write_text('Shared')
        cmd = dict(language='python', purpose='test', argv=[sys.executable, '-c', 'print(1)'])
        rid = c.start(stories=[dict(id='A', title='first'), dict(id='B', title='second')],
                      commands=[cmd], init_git=True, allow_empty_commit=True)
        pause = c.wait(rid, 'waiting', 'offer_review')
        self.assertIsNone(pause['story_id'])
        self.assertEqual(pause['decision']['details']['stories'], ['A', 'B'])
        events = c.engine.events(rid)
        self.assertEqual([(e['phase'],e['story_id']) for e in events if e['kind']=='phase_completed'],
                         [('build','A'),('verify','A'),('build','B'),('verify','B')])
        c.decide(rid, pause, answer)
        if approve:
            gate = c.wait(rid, 'waiting', 'approve')
            if answer == 'skip':
                report = next(a for a in gate['artifacts'] if a['name']=='summary_report.md')
                self.assertIsNone(report['story_id'])
                self.assertIn('verify · B', (Path(gate['workspace'])/report['path']).read_text('utf-8'))
            c.decide(rid, gate, 'accept')
        c.wait(rid, 'done')
        events = c.engine.events(rid)
        self.assertEqual(sum(e['kind']=='waiting' and e['payload']['kind']=='offer_review' for e in events), 1)
        reviews = [e['story_id'] for e in events if e['kind']=='phase_completed' and e['phase']=='review']
        self.assertEqual(reviews, ['A','A','B','B'] if answer=='review' else [])

    def test_manual_skip_reports_before_combined_approval(self):
        self.check_review_route('manual','skip',True)

    def test_gate_rejection_resets_consecutive_clean_reviews(self):
        c = self.case
        c.enable('build', 'review', 'approve')
        review = c.cfg['phases']['review']
        review['settings'].update(trigger='immediate', clean_runs_required=2, roles=['correctness'])
        review['gate'].update(mode='agent', reviewers=['judge'], max_retries=1)
        c.gates = [{'verdict': verdict} for verdict in ('pass', 'reject', 'pass', 'pass')]
        rid = c.start(init_git=True, allow_empty_commit=True)
        approval = c.wait(rid, 'waiting', 'approve')
        attempts = [call for call in c.calls if 'Review the current story changes' in call['prompt']]
        self.assertEqual(len(attempts), 4)
        self.assertEqual(c.gates, [])
        c.decide(rid, approval, 'accept')
        c.wait(rid, 'done')

    def test_without_approval_decline_finishes_task(self):
        self.check_review_route('manual','skip',False)

    def test_pre_commit_without_autocommit_offers_both_stories(self):
        self.check_review_route('pre_commit','review',True)

    def test_existing_hook_reviews_first_story_and_offers_only_second(self):
        c = self.case
        c.enable('build','verify','review','approve')
        c.cfg['phases']['verify']['settings'].update(checks=['test'], post_code=False)
        c.cfg['phases']['review']['settings'].update(trigger='pre_commit', clean_runs_required=1)
        c.cfg['completion']['auto_commit'] = True
        repo = Path(c.project['path'])
        subprocess.run(['git','init','-q',str(repo)],check=True)
        hook = repo / '.git' / 'hooks' / 'pre-commit'
        hook.write_bytes(b'#!/bin/sh\ntest ! -f second.txt\n')
        hook.chmod(0o700)
        (repo / '.wf-composer' / 'context_pack.md').write_text('Shared')
        cmd = dict(language='python',purpose='test',argv=[sys.executable,'-c','print(1)'])
        rid = c.start(stories=[dict(id='A',title='first'),dict(id='B',title='second')],
                      commands=[cmd],allow_empty_commit=True)
        offer = c.wait(rid,'waiting','offer_review')
        self.assertEqual(offer['decision']['details']['stories'],['B'])
        events = c.engine.events(rid)
        hooks = [(e['story_id'],e['payload']['triggered']) for e in events if e['kind']=='pre_commit_hook']
        self.assertEqual(hooks,[('A',True),('B',False)])
        self.assertEqual([e['story_id'] for e in events if e['kind']=='phase_completed'
                          and e['phase']=='review'],['A'])
        c.decide(rid,offer,'skip')
        c.wait(rid,'waiting','approve')

    def check_manual_plan(self, action):
        c = self.case
        c.enable('plan')
        c.cfg['phases']['plan']['gate'].update(mode='agent', max_retries=0)
        c.cfg['phases']['plan']['settings']['auto_slice'] = True
        c.gates = [{'verdict':'reject','feedback':'Specify input'}]
        tree = [{'id':'E','title':'Epic','description':'Features',
                 'stories':[{'id':'S','title':'Story','description':'Update'}]}]
        proposals = []

        def runner(**kwargs):
            if 'Decompose the following task' in kwargs['prompt']:
                proposals.append(kwargs['prompt'])
                return dict(status='ok',text=json.dumps(tree),session_id='slice')
            return c.run_model(**kwargs)

        c.engine.runner = runner
        rid = c.start()
        pause = c.wait(rid, 'waiting','attempt_limit')
        initial = pause['decision']['details']['text']
        revised = 'Approved manual edit' if action!='accept' else initial
        c.decide(rid, pause, action, {'text':revised} if action!='accept' else {})
        proposal = c.wait(rid,'waiting','hierarchy')
        self.assertEqual(len(proposals), 1)
        self.assertIn(revised, proposals[0])
        c.decide(rid,proposal,'accept')
        final = c.wait(rid,'done')
        self.assertEqual([s['id'] for s in final['stories']], ['S'])
        self.assertEqual(final['map_progress']['epics'], [
            dict(id='E',title='Epic',description='Features',story_ids=['S'])])
        report = next(a for a in final['artifacts'] if a['name']=='summary_report.md')
        content = (Path(final['workspace']) / report['path']).read_text('utf-8')
        self.assertIn(revised,content)
        if action!='accept':
            self.assertNotIn(initial, content)
        judges = [call for call in c.calls if 'Assess this phase output' in call['prompt']]
        hierarchy = [j for j in judges if "Оцени только предложенную иерархию" in j["prompt"]]
        self.assertEqual(len(hierarchy), 1)
        self.assertEqual(len(judges) - len(hierarchy), 2 if action=='edit_review' else 1)

    def test_plan_accept_after_limit_continues_auto_slice(self):
        self.check_manual_plan('accept')

    def test_edited_plan_reaches_auto_slice_and_report(self):
        self.check_manual_plan('edit_accept')

    def test_reviewed_edit_reaches_auto_slice_and_report(self):
        self.check_manual_plan('edit_review')

    def test_manual_decomposition_waits_for_approved_stories_and_resumes_in_order(self):
        c = self.case
        c.enable('plan', 'build')
        c.cfg['phases']['plan']['settings']['decomposition_mode'] = 'manual'
        (Path(c.project['path']) / '.wf-composer' / 'context_pack.md').write_text('Shared')
        run = c.start(init_git=True, allow_empty_commit=True)
        waiting = c.wait(run, 'waiting', 'manual_hierarchy')
        self.assertEqual(waiting['phase'], 'plan')
        self.assertEqual(waiting['stories'], [])
        self.assertFalse(any('Decompose the following task' in call['prompt'] for call in c.calls))
        c.engine = engine_tests.Engine(c.store, runner=c.run_model)
        with self.assertRaisesRegex(ValueError, 'хотя бы одну Story'):
            c.decide(run, waiting, 'accept', {'epics': [], 'hierarchy_revision': 0})
        tree = [{'id': 'E', 'title': 'Epic', 'stories': [{'id': sid, 'title': sid} for sid in ('A', 'B')]}]
        draft = c.engine.hierarchy.save_draft(c.task['id'], tree, revision=0)
        with self.assertRaisesRegex(ValueError, 'changed'):
            c.decide(run, waiting, 'accept', {'epics': tree, 'hierarchy_revision': 0})
        args = {'epics': tree, 'hierarchy_revision': draft['revision']}
        c.decide(run, waiting, 'accept', args)
        c.wait(run, 'done')
        self.assertEqual(c.decide(run, waiting, 'accept', args)['status'], 'done')
        self.assertEqual([event['story_id'] for event in c.engine.events(run)
                          if event['phase'] == 'build' and event['kind'] == 'phase_started'], ['A', 'B'])
        c.cfg['phases']['build']['enabled'] = False
        self.assertEqual([s['id'] for s in c.wait(c.start(), 'done')['stories']], ['A', 'B'])
        from wf_composer.project_workspace import project_workspace
        overview, = project_workspace(c.store, c.project['id'])
        self.assertEqual(overview['story_phases'], {'A': 'backlog', 'B': 'backlog'})
        self.assertTrue(overview['planning_only'])
        self.assertEqual(overview['progress_sum'], 0)

    def test_empty_accepted_tree_keeps_whole_task_build(self):
        c = self.case
        c.enable('plan','build','approve')
        c.cfg['phases']['plan']['settings']['auto_slice'] = True
        tree = [{'id':'E','title':'Epic','stories':[],'description':'Work'}]
        proposal = [dict(tree[0], stories=[{'id':'S','title':'First','description':'Part'}])]

        def runner(**kwargs):
            if 'Decompose the following task' in kwargs['prompt']:
                return dict(status='ok',text=json.dumps(proposal),session_id='slice')
            return c.run_model(**kwargs)

        c.engine.runner = runner
        for empty in ([], tree):
            with self.subTest(empty=empty):
                rid = c.start(init_git=True,allow_empty_commit=True)
                offer = c.wait(rid,'waiting','hierarchy')
                c.decide(rid,offer,'edit_accept',{'text':json.dumps(empty)})
                approval = c.wait(rid,'waiting','approve')
                self.assertEqual(approval['decision']['details']['stories'],[c.task['id']])
                self.assertEqual([e['story_id'] for e in c.engine.events(rid)
                                  if e['kind']=='phase_completed' and e['phase']=='build'],[c.task['id']])
                c.decide(rid,approval,'accept')
                c.wait(rid,'done')
