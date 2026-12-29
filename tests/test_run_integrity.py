"""Regression scenarios using real run storage, Git and local command execution."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

import test_pipeline_engine as support
from wf_composer.pipeline import DecisionConflict, Engine
from wf_composer.project_workspace import project_workspace


@pytest.fixture
def case():
    c = support.EngineTests()
    c.setUp()
    try:
        yield c
    finally:
        c.doCleanups()


def build(c, *others, commands=None, merge=False):
    c.enable('build', *others)
    if 'verify' in others:
        c.cfg['phases']['verify']['settings'].update(checks=['test'], post_code=False)
    return c.start(init_git=True, allow_empty_commit=True, commands=commands, merge=merge)


def phases(c, rid):
    return [e['phase'] for e in c.engine.events(rid) if e['kind'] == 'phase_started']


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()


def reply(value):
    return dict(status='ok', text=value if isinstance(value, str) else json.dumps(value), session_id='mock')


def test_restart_on_another_branch_blocks_build_until_restored(case):
    c = case
    c.cfg['phases']['plan']['gate']['mode'] = 'human'
    rid = build(c, 'plan')
    gate = c.wait(rid, 'waiting', 'gate')
    wt = Path(gate['workspace'])
    git(wt, 'switch', '-c', 'other')
    c.engine = Engine(c.store, runner=c.run_model)
    c.decide(rid, gate, 'accept')
    failure = c.wait(rid, 'waiting', 'operation_failed')
    assert 'branch' in failure['decision']['prompt']
    assert not (wt / 'first.txt').exists()
    assert not any(call['writable'] for call in c.calls)
    git(wt, 'switch', gate['git_branch'])
    c.decide(rid, failure, 'retry')
    c.wait(rid, 'done')
    assert (wt / 'first.txt').read_text() == 'applied'


def test_review_and_approval_are_bound_to_delivered_tree(case):
    c = case
    c.cfg['phases']['review']['gate']['mode'] = 'human'
    c.cfg['phases']['review']['settings']['clean_runs_required'] = 2
    c.cfg['completion']['auto_commit'] = True
    def run(**kwargs):
        if 'Conventional Commits' in kwargs['prompt']:
            return reply('feat: deliver verified changes')
        return c.run_model(**kwargs)
    c.engine.runner = run
    cmd = dict(purpose='test', language='python', argv=[sys.executable, '-c',
        "from pathlib import Path; assert Path('first.txt').read_text() in ('applied', 'v2')"])
    rid = build(c, 'verify', 'review', 'approve', commands=[cmd], merge=True)
    gate = c.wait(rid, 'waiting', 'gate')
    wt = Path(gate['workspace'])
    root = Path(c.project['path'])
    base = git(root, 'rev-parse', 'HEAD')
    first_tree = gate['decision']['details']['snapshot']
    (wt / 'first.txt').write_text('v2')
    c.decide(rid, gate, 'accept')
    stale = c.wait(rid, 'waiting', 'workspace_changed')
    assert git(wt, 'rev-parse', 'HEAD') == base
    c.decide(rid, stale, 'retry')
    for _ in range(2):
        gate = c.wait(rid, 'waiting', 'gate')
        assert gate['decision']['details']['snapshot'] != first_tree
        c.decide(rid, gate, 'accept')
    approval = c.wait(rid, 'waiting', 'approve')
    assert phases(c, rid).count('verify') == 2
    (wt / 'extra.txt').write_text('unchecked')
    c.engine = Engine(c.store, runner=run)
    c.decide(rid, approval, 'accept')
    stale = c.wait(rid, 'waiting', 'workspace_changed')
    assert git(wt, 'rev-parse', 'HEAD') == git(root, 'rev-parse', 'HEAD') == base
    (wt / 'extra.txt').unlink()
    c.decide(rid, stale, 'retry')
    for _ in range(2):
        c.decide(rid, c.wait(rid, 'waiting', 'gate'), 'accept')
    new = c.wait(rid, 'waiting', 'approve')
    assert new['decision']['decision_id'] != approval['decision']['decision_id']
    assert phases(c, rid).count('verify') == 3
    c.decide(rid, new, 'accept')
    assert c.wait(rid, 'done')['delivery']['merged']
    assert git(root, 'rev-parse', 'HEAD^{tree}') == new['decision']['details']['snapshot']['tree']
    assert (root / 'first.txt').read_text() == 'v2'
    assert not (root / 'extra.txt').exists()


def test_build_requires_files_or_explicit_evidence(case):
    c = case
    c.engine.runner = lambda **kwargs: reply('Не удалось создать файл, изменения не внесены.')
    rid = build(c)
    failed = c.wait(rid, 'waiting', 'operation_failed')
    assert 'Не удалось создать файл' in failed['decision']['prompt']
    c.engine.runner = c.run_model
    c.decide(rid, failed, 'retry')
    assert (Path(c.wait(rid, 'done')['workspace']) / 'first.txt').is_file()


def test_review_without_evidence_requires_a_real_decision(case):
    c = case
    review = c.cfg['phases']['review']
    review['settings'].update(roles=[], thresholds={}, clean_runs_required=2)
    review['gate']['mode'] = 'off'
    analyses = []
    def run(**kwargs):
        if 'Review · анализ заключений' in kwargs['prompt']:
            analyses.append(kwargs)
            return reply(dict(route="approve", reason="Reviewed the changes directly"))
        return c.run_model(**kwargs)
    c.engine.runner = run
    rid = build(c, 'review')
    c.wait(rid, 'done')
    assert len(analyses) == 2 and all(not call["writable"] for call in analyses)


def test_security_rejection_still_requires_approval_after_correction(case):
    c = case
    c.cfg['phases']['review']['settings'].update(roles=['security'], clean_runs_required=1)
    c.cfg['phases']['approve']['settings'].update(condition='any_trigger', triggers=['security'])
    answers = iter(['reject', 'pass'])
    def run(**kwargs):
        if 'Review · анализ заключений' in kwargs['prompt']:
            return reply(dict(route="build", reason="Repair security finding"))
        if 'Review the current story changes as security' in kwargs['prompt']:
            return reply(dict(verdict=next(answers), feedback='Review finding'))
        return c.run_model(**kwargs)
    c.engine.runner = run
    rid = build(c, 'review', 'approve')
    approval = c.wait(rid, 'waiting', 'approve')
    assert approval['decision']['details']['reasons'] == ['security']
    assert phases(c, rid).count('build') == 2


def hierarchy(title):
    return [dict(id='E', title='Epic', description='Features',
                 stories=[dict(id='S', title=title, description='Details')])]


def auto_plan(c):
    c.enable('plan')
    c.cfg['phases']['plan']['settings']['auto_slice'] = True
    c.engine.runner = lambda **kw: (reply(hierarchy('Generated')) if 'Decompose the following task' in kw['prompt']
                                    else c.run_model(**kw))
    return c.start()


def test_skip_generated_plan_preserves_manual_draft(case):
    c = case
    previous = c.engine.hierarchy.save_draft(c.task['id'], hierarchy('Hand-written'))
    rid = auto_plan(c)
    pause = c.wait(rid, 'waiting', 'hierarchy')
    assert pause['decision']['details']['epics'] == previous['draft']
    assert pause['decision']['details']['generated'] == hierarchy('Generated')
    assert c.engine.hierarchy.get(c.task['id']) == previous
    c.decide(rid, pause, 'skip')
    c.wait(rid, 'done')
    assert c.engine.hierarchy.get(c.task['id']) == previous


def test_generated_plan_can_replace_a_draft_only_by_explicit_choice(case):
    c = case
    c.engine.hierarchy.save_draft(c.task['id'], hierarchy('Hand-written'))
    rid = auto_plan(c)
    pause = c.wait(rid, 'waiting', 'hierarchy')
    c.decide(rid, pause, 'accept_generated')
    assert c.wait(rid, 'done')['stories'] == hierarchy('Generated')[0]['stories']
    assert c.engine.hierarchy.get(c.task['id'])['accepted'] == hierarchy('Generated')


@pytest.mark.parametrize('action', ['accept', 'edit_accept', 'skip'])
def test_board_change_replaces_stale_plan_decision(case, action):
    c = case
    rid = auto_plan(c)
    old = c.wait(rid, 'waiting', 'hierarchy')
    saved = c.engine.hierarchy.save_draft(c.task['id'], hierarchy('Board edit'))
    args = {'text':json.dumps(hierarchy('Other'))} if action == 'edit_accept' else {}
    current = c.decide(rid, old, action, args)
    assert current['status'] == 'waiting'
    assert current['decision']['decision_id'] != old['decision']['decision_id']
    assert current['decision']['details']['epics'] == saved['draft']
    if action == 'edit_accept':
        assert current['decision']['details']['previous_edit'] == args['text']
    assert c.engine.hierarchy.get(c.task['id']) == saved
    with pytest.raises(DecisionConflict):
        c.decide(rid, old, 'accept')
    c.decide(rid, current, action, args)
    c.wait(rid, 'done')
    now = c.engine.hierarchy.get(c.task['id'])
    if action == 'skip':
        assert now == saved
    else:
        assert now['accepted'] == (hierarchy('Other') if action == 'edit_accept' else saved['draft'])


def test_registered_check_is_reused_after_build_correction(case):
    c = case
    c.enable('build', 'verify')
    c.cfg['phases']['verify']['settings'].update(checks=['lint'], post_code=False)
    argv = [sys.executable, '-c', "from pathlib import Path; assert Path('first.txt').read_text() != 'applied'"]
    def run(**kwargs):
        if 'Verify · анализ результатов' in kwargs['prompt']:
            failed = (Path(kwargs['workspace']) / 'first.txt').read_text() == 'applied'
            return reply(dict(route='build' if failed else 'review', reason='Check first.txt'))
        if 'Propose the argv' in kwargs['prompt']:
            return reply(dict(argv=argv))
        return c.run_model(**kwargs)
    c.engine.runner = run
    rid = c.start(init_git=True, allow_empty_commit=True)
    pause = c.wait(rid, 'waiting', 'register_lint')
    c.decide(rid, pause, 'register')
    c.wait(rid, 'done')
    assert phases(c, rid) == ['build', 'verify', 'build', 'verify', 'complete']
    assert sum(e['kind'] == 'waiting' for e in c.engine.events(rid)) == 1


def test_missing_program_reaches_verify_before_any_human_decision(case):
    observed = []
    def judge(**kwargs):
        if "Verify · анализ результатов" in kwargs["prompt"]:
            observed.append(kwargs["prompt"])
            return reply(dict(route="human", reason="Choose an installed test runner"))
        return case.run_model(**kwargs)
    case.engine.runner = judge
    rid = build(case, "verify", commands=[dict(purpose="test", language="other",
                                               argv=["missing-composer-check-program"])])
    waiting = case.wait(rid, "waiting", "quality_intervention")
    assert len(observed) == 1 and "missing-composer-check-program" in observed[0]
    assert waiting["decision"]["details"]["result"]["route"] == "human"


def test_launch_failure_retries_only_the_failed_command(case, monkeypatch):
    from wf_composer import phase_quality
    c = case
    c.cfg['phases']['build']['settings']['max_corrections'] = 0
    commands = [dict(purpose='test', language='python', argv=[sys.executable, '-c', 'print(1)']),
                dict(purpose='test', language='other', argv=['missing-composer-check-program'])]
    # A missing executable now yields an observation for Verify. Simulate an
    # infrastructure exception before the runner can return any observation.
    invoke = phase_quality._run
    def interrupted(root, argv, timeout):
        if argv == commands[1]['argv']:
            raise OSError('Runner interrupted for ' + argv[0])
        return invoke(root, argv, timeout)
    monkeypatch.setattr(phase_quality, '_run', interrupted)
    rid = build(c, 'verify', commands=commands)
    failed = c.wait(rid, 'waiting', 'operation_failed')
    assert 'missing-composer-check-program' in failed['decision']['prompt']
    calls = []
    def repaired(root, argv, timeout):
        calls.append(argv)
        return dict(argv=argv, exit_code=0, output='', error='')
    monkeypatch.setattr(phase_quality, '_run', repaired)
    c.engine = Engine(c.store, runner=c.run_model)
    c.decide(rid, failed, 'retry')
    c.wait(rid, 'done')
    assert calls == [commands[1]['argv']]
    assert phases(c, rid) == ['build', 'verify', 'complete']


def test_pending_and_stopped_approval_do_not_complete_the_task(case):
    c = case
    rid = build(c, 'approve')
    c.wait(rid, 'waiting', 'approve')
    for status in ('waiting', 'stopped'):
        if status == 'stopped':
            c.engine.request_control(rid, 'stop')
        task, = project_workspace(c.store, c.project['id'])
        assert task['status'] == status
        assert task['story_phases'] == {c.task['id']: 'build'}
        assert task['progress_sum'] == 40
