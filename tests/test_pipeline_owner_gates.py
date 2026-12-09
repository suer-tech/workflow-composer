import unittest
from contextlib import closing
from pathlib import Path

import test_pipeline_engine as harness
from wf_composer.pipeline import Engine


class OwnerGateTests(unittest.TestCase):
    def setUp(self):
        self.case = harness.EngineTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def test_clean_plan_waits_for_human_before_build(self):
        c = self.case
        c.enable('plan', 'build')
        c.cfg['phases']['plan']['gate'].update(mode='hybrid', human_condition='on_findings')
        rid = c.start(init_git=True, allow_empty_commit=True)
        pause = c.wait(rid, 'waiting', 'gate')
        self.assertEqual(pause['decision']['details']['result']['text'], 'Plan revision 1')
        self.assertFalse(any('Implement this story' in call['prompt'] for call in c.calls))
        c.decide(rid, pause, 'accept')
        c.wait(rid, 'done')
        self.assertTrue(any('Implement this story' in call['prompt'] for call in c.calls))

    def combined_approval(self, mode):
        c = self.case
        c.enable('build', 'approve')
        (Path(c.project['path']) / '.wf-composer' / 'context_pack.md').write_text('Shared')
        approve = c.cfg['phases']['approve']
        approve['settings']['condition'] = 'always'
        approve['gate'].update(mode=mode, reviewers=['quality', 'delivery'], model='fallback',
                               reviewer_models={'quality': 'chosen'})
        c.gates = [{'verdict': 'reject', 'feedback': 'Coverage gap'}, {'verdict': 'pass', 'feedback': 'Ready'}]
        rid = c.start(stories=[dict(id='A', title='first'), dict(id='B', title='second')],
                      init_git=True, allow_empty_commit=True)
        pause = c.wait(rid, 'waiting', 'approve')
        decision = pause['decision']
        self.assertEqual(decision['actions'], ['accept', 'rework'])
        advisory = mode in ('agent', 'hybrid')
        expected = [
            dict(reviewer='quality', model='chosen', verdict='reject', feedback='Coverage gap'),
            dict(reviewer='delivery', model='fallback', verdict='pass', feedback='Ready'),
        ] if advisory else []
        self.assertEqual(decision['details']['recommendations'], expected)
        c.engine = Engine(c.store, runner=c.run_model)
        self.assertEqual(c.engine.state(rid)['decision'], decision)
        c.decide(rid, pause, 'accept')
        c.wait(rid, 'done')
        events = c.engine.events(rid)
        waits = [e['payload'] for e in events if e['kind'] == 'waiting']
        self.assertEqual(waits, [decision])
        with closing(c.store.connect()) as db:
            rows = db.execute("SELECT agent,model FROM calls WHERE phase='approve' ORDER BY rowid").fetchall()
        self.assertEqual(list(map(tuple, rows)), [(r['reviewer'], r['model']) for r in expected])
        for call in c.calls:
            if call['model'] in ('chosen', 'fallback'):
                self.assertIn('"first.txt"', call['prompt'])
                self.assertIn('"second.txt"', call['prompt'])

    def test_hybrid_combines_reject_and_pass_before_final_acceptance(self):
        self.combined_approval('hybrid')

    def test_agent_combines_reject_and_pass_before_final_acceptance(self):
        self.combined_approval('agent')

    def test_human_requests_one_combined_decision(self):
        self.combined_approval('human')

    def test_off_requests_one_combined_decision(self):
        self.combined_approval('off')

    def test_inapplicable_approve_skips_judges_and_decision(self):
        c = self.case
        c.enable('build', 'approve')
        approve = c.cfg['phases']['approve']
        approve['settings'].update(condition='any_trigger', triggers=['security'])
        approve['gate']['mode'] = 'agent'
        rid = c.start(init_git=True, allow_empty_commit=True)
        c.wait(rid, 'done')
        self.assertFalse(any('Assess this phase output' in call['prompt'] for call in c.calls))
        self.assertFalse(any(e['kind'] == 'waiting' for e in c.engine.events(rid)))

    def test_incomplete_recommendation_retries_only_the_affected_reviewer(self):
        c = self.case
        c.enable('build', 'approve')
        approve = c.cfg['phases']['approve']
        approve['settings']['condition'] = 'always'
        approve['gate'].update(mode='agent', reviewers=['first', 'second'])
        c.gates = [{'verdict': 'pass', 'feedback': 'Tests passed'},
                   {'verdict': 'reject'}, {'verdict': 'reject', 'feedback': 'Missing case'}]
        rid = c.start(init_git=True, allow_empty_commit=True)
        pause = c.wait(rid, 'waiting', 'operation_failed')
        self.assertIn('second', pause['decision']['prompt'])
        c.decide(rid, pause, 'retry')
        decision = c.wait(rid, 'waiting', 'approve')
        self.assertEqual([r['feedback'] for r in decision['decision']['details']['recommendations']],
                         ['Tests passed', 'Missing case'])
        c.decide(rid, decision, 'accept')
        c.wait(rid, 'done')
        with closing(c.store.connect()) as db:
            rows = db.execute("SELECT agent FROM calls WHERE phase='approve' ORDER BY rowid").fetchall()
        self.assertEqual([r[0] for r in rows], ['first', 'second', 'second'])
