"""Persisted, sequential workflow execution, with one active worker per run."""
import json
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from . import projects
from .codex import run_codex
from .engine_context import RunContext, Suspend
from .engine_storage import SCHEMA, dump, load_run, now, record, tx, uid

class DecisionConflict(ValueError):
    pass

def item(phase, story=None, **extra):
    return {'id':uid(),'phase':phase,'story_id':story,**extra}

def cycle(phases, story):
    return [item(p,story) for p in phases if p in ('test_first','build','verify','review')]

def flatten(hierarchy):
    return [s for node in hierarchy for s in node.get('stories',[node])]

class Engine:
    def __init__(self,store,*,runner=None,browser=None):
        self.store = store
        self.runner = runner or run_codex
        self.browser = browser
        self.lock = threading.Lock()
        with tx(store) as db:
            for stmt in SCHEMA:
                db.execute(stmt)
            columns = {r['name'] for r in db.execute('PRAGMA table_info(calls)')}
            for column in ('agent', 'attempt_id'):
                if column not in columns:
                    db.execute('ALTER TABLE calls ADD COLUMN ' + column + ' TEXT')
            # One Engine is created during server startup; never replay in-flight external writes.
            for row in db.execute("SELECT * FROM runs WHERE status='running'").fetchall():
                state = json.loads(row['state_json'])
                self._pause(db,row,state,'recovery','interrupted','Execution interrupted. Inspect the worktree before retrying.',
                            ['stop'] if state['queue'][0].get('pending_write') else ['retry','stop'],
                            {'pending_write':state['queue'][0].get('pending_write')})
                db.execute("UPDATE calls SET status='interrupted',finished_at=? WHERE run_id=? AND status='running'",
                           (now(),row['run_id']))
                self._resolve_waiting_request(db, row['run_id'], state)
        from .engine_hierarchy import HierarchyService
        self.hierarchy = HierarchyService(store, self.runner)

    def start(self,task_id,config,*,workspace=None,base_sha=None,stories=None,commands=None,
              base_branch=None,init_git=False,allow_empty_commit=False,merge=False):
        # A concurrent HTTP request must observe the active run before it
        # can allocate a second worktree or change the task's Git binding.
        with self.lock:
            return self._start(task_id,config,workspace=workspace,base_sha=base_sha,stories=stories,
                               commands=commands,base_branch=base_branch,init_git=init_git,
                               allow_empty_commit=allow_empty_commit,merge=merge)

    def _start(self,task_id,config,*,workspace,base_sha,stories,commands,
               base_branch,init_git,allow_empty_commit,merge):
        from .config import effective_phases, normalise_config
        from .settings import SettingsService
        from .git_ops import prepare_worktree
        cfg = normalise_config(config)
        phases = list(effective_phases(cfg))
        run_id = uid()
        task = projects.get_task(self.store, task_id)
        project = projects.get_project(self.store,task['project_id'])
        with closing(self.store.connect()) as db:
            if db.execute("SELECT 1 FROM runs WHERE task_id=? AND status IN ('waiting','running')",(task_id,)).fetchone():
                raise DecisionConflict('This task already has an active run')
        if stories is None:
            with closing(self.store.connect()) as db:
                saved = db.execute("SELECT hierarchy_json FROM engine_hierarchy WHERE task_id=?",(task_id,)).fetchone()
            stories = json.loads(saved[0]) if saved else []
        stories = flatten(stories)
        ids = [s.get('id') for s in stories]
        if any(not isinstance(i,str) or not i.strip() for i in ids) or len(set(ids)) != len(ids):
            raise ValueError('Story IDs must be unique non-empty strings')
        if 'build' in phases:
            binding = prepare_worktree(self.store,task_id,base_branch,init_git=init_git,
                allow_empty_commit=allow_empty_commit,run_id=run_id)
            if workspace and Path(workspace).resolve() != Path(binding['worktree']).resolve():
                raise ValueError('Build requires the worktree allocated to this run')
            workspace,base_sha = binding['worktree'],binding['base_sha']
            task.update(binding)
        else:
            workspace = workspace or project['path']
            if Path(workspace).resolve() != Path(project['path']).resolve():
                raise ValueError('Planning requires the selected project workspace')
        hierarchical = bool(stories)
        waits_for_stories = 'plan' in phases and cfg['phases']['plan']['settings'].get('decomposition_mode') == 'manual'
        if not stories and not waits_for_stories:
            stories = [{'id':task_id,'title':task['prompt'],'description':task['prompt']}]
        queue = [item(p) for p in phases if p in ('enrich','architect','plan')]
        queue += [entry for s in stories for entry in cycle(phases,s['id'])]
        if 'approve' in phases:
            queue.append(item('approve'))
        queue.append(item('complete'))
        state = dict(status='running',task=task,project_root=project['path'],queue=queue,
            stories=stories,hierarchical=hierarchical,phases=phases,sessions={},results=[],artifacts={},
            prompts=SettingsService(self.store).prompt_snapshot(task['project_id']),
            commands=projects.list_commands(self.store,task['project_id']) if commands is None else commands,
            counts={},clean={},signals=[],review_choice={},merge=merge)
        with tx(self.store) as db:
            try:
                db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(run_id,task_id,project['id'],
                    str(Path(workspace).resolve()),base_sha,None,None,'running',0,dump(cfg),dump(state),now(),now()))
            except sqlite3.IntegrityError as exc:
                raise DecisionConflict('Task already running') from exc
            record(db,run_id,state,'started',{'phases':phases})
        self._launch(run_id)
        return run_id

    def state(self,run_id):
        with closing(self.store.connect()) as db:
            row,s = load_run(db,run_id)
            request = db.execute("SELECT action FROM run_requests WHERE run_id=?", (run_id,)).fetchone()
            binding = db.execute("SELECT branch FROM task_worktrees WHERE run_id=? AND task_id=?",
                                 (run_id, row['task_id'])).fetchone()
        result = {k:row[k] for k in row.keys() if k not in ('state_json','config_json')}
        result.update(pending_control=request[0] if request else None, git_branch=binding[0] if binding else None,
                      worktree_count=int(bool(binding) and row['status'] in ('running','waiting')),
                      decision=s.get('decision'), stories=s['stories'], config=json.loads(row['config_json']),
                      artifacts=[{'story_id':sid or None,'name':k,'path':v} for sid,a in s['artifacts'].items()
                                 for k,v in a.items()],delivery=s.get('delivery'))
        return result

    def request_control(self, run_id, action):
        if action not in ('stop', 'pause'):
            raise ValueError('Неизвестное действие запуска')
        with tx(self.store) as db:
            row, state = load_run(db, run_id)
            if row['status'] == 'waiting':
                if action == 'stop':
                    self._stop(db, run_id, state)
            elif row['status'] == 'running':
                if row['phase'] == 'complete':
                    raise DecisionConflict('Поставка уже выполняется')
                # A later pause must never undo an accepted stop request.
                db.execute("""INSERT INTO run_requests VALUES(?,?) ON CONFLICT(run_id)
                              DO UPDATE SET action=excluded.action WHERE action!='stop'""", (run_id, action))
            elif row['status'] != 'stopped' or action != 'stop':
                raise DecisionConflict('Запуск уже завершён')
        if state['status'] == 'stopped':
            self._close_browsers(run_id, state)
        return self.state(run_id)

    def _close_browsers(self, run_id, state):
        if self.browser:
            for story in state['stories']:
                self.browser.close_story(run_id, story['id'])

    @staticmethod
    def _stop(db, run_id, state):
        state.update(status='stopped')
        state.pop('decision', None)
        state.pop('answer_key', None)
        record(db, run_id, state, 'stopped')

    def _resolve_waiting_request(self, db, run_id, state):
        # A real gate already provides the requested pause and must retain its answers.
        request = db.execute("DELETE FROM run_requests WHERE run_id=? RETURNING action", (run_id,)).fetchone()
        if request and request[0] == 'stop':
            self._stop(db, run_id, state)

    def events(self,run_id,after=0):
        with closing(self.store.connect()) as db:
            rows = db.execute('SELECT * FROM events WHERE run_id=? AND id>? ORDER BY id LIMIT 1000',
                              (run_id,int(after)))
            return [dict(dict(row),payload=json.loads(row['payload'])) for row in rows]

    def _pause(self,db,row,state,key,kind,prompt,actions,details):
        revision = row['revision'] + 1
        decision = dict(decision_id=uid(),revision=revision,kind=kind,prompt=prompt,actions=actions,details=details)
        state.update(status='waiting',decision=decision,answer_key=key)
        db.execute('INSERT INTO engine_decisions VALUES(?,?,?,NULL,NULL)',
                   (decision['decision_id'],row['run_id'],revision))
        record(db,row['run_id'],state,'waiting',decision)

    def _wait(self,ctx,key,kind,prompt,actions,details):
        with tx(self.store) as db:
            row,_ = load_run(db,ctx.run_id)
            if kind=='operation_failed':
                db.execute("UPDATE calls SET status='interrupted',finished_at=? WHERE run_id=? AND status='running'",
                           (now(),ctx.run_id))
            self._pause(db,row,ctx.state,key,kind,prompt,actions,details)
            self._resolve_waiting_request(db, ctx.run_id, ctx.state)
        if ctx.state['status'] == 'stopped':
            self._close_browsers(ctx.run_id, ctx.state)

    def decide(self,run_id,decision_id,revision,action,args=None):
        args = {} if args is None else args
        if not isinstance(args,dict):
            raise ValueError('Expected decision arguments object')
        with tx(self.store) as db:
            row,s = load_run(db,run_id)
            prev = db.execute('SELECT * FROM engine_decisions WHERE run_id=? AND decision_id=?',
                              (run_id,decision_id)).fetchone()
            if prev and prev['action'] is not None and prev['revision']==revision and prev['action']==action and json.loads(prev['args'])==args:
                return self.state(run_id)
            d = s.get('decision')
            if not d or d['decision_id'] != decision_id or d['revision'] != revision:
                raise DecisionConflict('Stale decision')
            if action not in d['actions']:
                raise ValueError('Unavailable decision action')
            _validate(d,action,args)
            db.execute('UPDATE engine_decisions SET action=?,args=? WHERE decision_id=?',(action,dump(args),decision_id))
            key = s.pop('answer_key')
            s.pop('decision')
            step = s['queue'][0]
            if key == 'manual_pause':
                s['status'] = 'running'
            elif key == 'recovery':
                if action == 'stop':
                    s['status']='failed'
                else:
                    s['status']='running'
                    rejected = step.pop('rejected_registration', None)
                    if rejected:
                        step.get('answers', {}).pop(rejected, None)
                    # Preserve successful actions, retry the specific failing dispatch.
                    if d['kind'] != 'interrupted' and step.get('bad_call'):
                        cache=step.get('calls',{})
                        prefix=step.pop('bad_call')
                        for k in list(cache):
                            if k==prefix or k.startswith(prefix+'/'):
                                del cache[k]
            else:
                if d['kind']=='manual_hierarchy':
                    if not isinstance(args.get('epics'), list):
                        raise ValueError('Требуется список эпиков.')
                    if type(args.get('hierarchy_revision')) is not int:
                        raise ValueError('Требуется версия иерархии.')
                    changed = self.hierarchy.update_in_transaction(db, row['task_id'], 'accept',
                                                                 args['epics'], args['hierarchy_revision'])
                    if not flatten(changed['accepted']):
                        raise ValueError('Добавьте хотя бы одну стори для продолжения Plan.')
                    step['resolved_hierarchy'] = changed['accepted']
                elif d['kind']=='hierarchy':
                    tree = json.loads(args['text']) if action=='edit_accept' else step['proposal']
                    changed = self.hierarchy.update_in_transaction(db, row['task_id'],
                        'discard' if action=='skip' else 'accept', tree, step['hierarchy_revision'])
                    step['resolved_hierarchy'] = [] if action == 'skip' else changed['accepted']
                step.setdefault('answers',{})[key]={'action':action,'args':args}
                if d['kind'].startswith('register_') and action=='reject':
                    step['rejected_registration'] = key
                s['status']='running'
            record(db,run_id,s,'decision',{'decision_id':decision_id,'action':action,'args':args})
        if s['status']=='running':
            self._launch(run_id)
        elif s['status']=='failed' and self.browser:
            for story in s['stories']:
                self.browser.close_story(run_id, story['id'])
        return self.state(run_id)

    def _launch(self,run_id):
        threading.Thread(target=self._drive,args=(run_id,),daemon=True,name='wf-'+run_id[:8]).start()

    def _drive(self,run_id):
        while True:
            with tx(self.store) as db:
                row,state=load_run(db,run_id)
                request = db.execute("DELETE FROM run_requests WHERE run_id=? RETURNING action", (run_id,)).fetchone()
                if state['status'] == 'running' and request:
                    if request[0] == 'stop':
                        self._stop(db, run_id, state)
                    else:
                        self._pause(db, row, state, 'manual_pause', 'manual_pause',
                                    'Запуск приостановлен перед следующей фазой.', ['resume'], {})
            if state['status'] != 'running':
                if state['status'] == 'stopped':
                    self._close_browsers(run_id, state)
                return
            ctx=RunContext(self,row,state)
            try:
                next_steps=self._step(ctx)
                if self.browser and (ctx.sid or ctx.item.get('pending_stories')):
                    # A deferred Review may still return this story to Build.
                    remaining = next_steps + state['queue'][1:]
                    pending = {step['story_id'] for step in remaining}
                    pending.update(sid for step in remaining for sid in step.get('pending_stories', ()))
                    finished = [ctx.sid] if ctx.sid else ctx.item['pending_stories']
                    for sid in finished:
                        if sid not in pending:
                            self.browser.close_story(run_id, sid)
                with tx(self.store) as db:
                    record(db,run_id,state,ctx.item.get('transition_event','phase_completed'),{'attempt_id':ctx.item['id']})
                    state['queue'][:1]=next_steps
                    if not state['queue']:
                        state['status']='done'
                        db.execute("DELETE FROM run_requests WHERE run_id=?", (run_id,))
                    record(db,run_id,state,'transition' if state['queue'] else 'done')
                if not state['queue']:
                    return
            except Suspend:
                return
            except Exception as exc:
                if isinstance(exc, sqlite3.Error):
                    # An aborted transaction may have modified the in-memory snapshot.
                    with closing(self.store.connect()) as db:
                        row, saved = load_run(db, run_id)
                    ctx = RunContext(self, row, saved)
                self._wait(ctx,'recovery','operation_failed',str(exc) or type(exc).__name__,
                           ['stop'] if ctx.item.get('pending_write') else ['retry','stop'],
                           {'phase':ctx.phase,'story_id':ctx.sid})
                return


    def _step(self,ctx):
        from .phase_content import execute_content, propose_hierarchy
        from .phase_quality import execute_quality
        from .phase_delivery import finish
        p,s,step=ctx.phase,ctx.state,ctx.item
        if p=='review':
            routed=self._route_review(ctx)
            if routed is not None:
                return routed
        if not step.get('entered'):
            step['entered']=True
            ctx.checkpoint('phase_started',{'attempt_id':step['id'],'feedback':step.get('feedback','')})
        if p=='complete':
            finish(ctx)
            return []
        if p=='approve':
            return self._approve(ctx)
        if 'result' not in step:
            if p in ('enrich','architect','plan'):
                result={'text':execute_content(ctx,p)}
            else:
                result=execute_quality(ctx,{'test_first':'Test-First','build':'Build','verify':'Verify','review':'Review'}[p]) or {}
            step['result']=result
            s['results'].append(dict(phase=p,story_id=ctx.sid,result=result,attempt_id=step['id']))
            for key,trigger in [('core_changed','ddd_core'),('contract_changed','contract'),('scanner_signals','security')]:
                if result.get(key) and trigger not in s['signals']:
                    s['signals'].append(trigger)
            ctx.checkpoint('phase_output',{'attempt_id':step['id']})
        result=step['result']
        if result.get('defect'):
            return self._correction(ctx,result.get('feedback',''))
        if not step.get('gate_accepted'):
            feedback=self._gate(ctx,result)
            if feedback is not None:
                retry=self._rejected(ctx,feedback)
                if retry is not None:
                    return retry
            step['gate_accepted']=True
        if p=='plan' and not ctx.sid and not s['hierarchical']:
            settings = ctx.config['phases']['plan']['settings']
            if settings.get('decomposition_mode') == 'manual':
                ctx.ask('manual_hierarchy', 'Введите эпики и стори, затем утвердите иерархию.', ['accept'])
            elif settings['auto_slice']:
                if 'proposal' not in step:
                    revision=self.hierarchy.get(ctx.task['id'])['revision']
                    proposal=propose_hierarchy(ctx)
                    with tx(self.store) as db:
                        draft=self.hierarchy.update_in_transaction(db,ctx.task['id'],'draft',proposal,revision)
                        step.update(proposal=proposal,hierarchy_revision=draft['revision'])
                        record(db,ctx.run_id,s,'hierarchy_proposed')
                ctx.ask('hierarchy','Accept the proposed stories or edit the proposal.', ['accept','edit_accept','skip'],
                        {'epics':step['proposal'],'text':dump(step['proposal'])})
            stories = flatten(step.get('resolved_hierarchy', []))
            if stories:
                s['stories']=stories
                s['hierarchical']=True
                s['queue'][1:]=[x for x in s['queue'][1:] if x['phase'] in ('approve','complete')]
                return [x for story in s['stories'] for x in cycle(s['phases'],story['id'])]
        if p=='review':
            n=s['clean'].get(ctx.sid,0)+1
            s['clean'][ctx.sid]=n
            if n<ctx.config['phases'][p]['settings']['clean_runs_required']:
                return [item('review',ctx.sid)]
        return []

    def _route_review(self,ctx):
        state, step = ctx.state, ctx.item
        if 'pending_stories' in step:
            pending = step['pending_stories']
            choice = ctx.ask('offer_review','Run the configured review?', ['review','skip'],
                             {'stories':pending})['action']
            state['review_choice'].update(dict.fromkeys(pending,choice))
            step['transition_event']='review_offer_resolved'
            if choice=='skip':
                from .phase_delivery import report
                report(ctx)
                return []
            return [item('review',sid) for sid in pending]
        trigger = ctx.config['phases']['review']['settings']['trigger']
        choice = state['review_choice'].get(ctx.sid)
        if choice=='review' or trigger=='immediate':
            return None
        if choice=='skip':
            return []
        if trigger=='pre_commit':
            from .phase_hook import pre_commit_signal
            if pre_commit_signal(ctx):
                state['review_choice'][ctx.sid]='review'
                return None
        queue = state['queue']
        offer = next((entry for entry in queue[1:] if 'pending_stories' in entry),None)
        if offer is None:
            offer = item('review',pending_stories=[])
            boundary = next(i for i,entry in enumerate(queue) if entry['phase'] in ('approve','complete'))
            queue.insert(boundary,offer)
        offer['pending_stories'].append(ctx.sid)
        step['transition_event']='review_deferred'
        return []

    def _review_output(self,ctx,result,reviewer):
        from .phase_content import architecture_rules
        prompt=('Assess this phase output as '+reviewer+'. Return only JSON '
                '{"verdict":"pass" or "reject","feedback":"...","findings":true or false}.\n'+dump(result))
        if ctx.phase=='approve':
            prompt+='\nGive an advisory verdict on all stories with a reason in feedback for the human decision.'
        if ctx.phase=='architect' and ctx.config['phases']['architect']['settings']['use_kb']:
            prompt+='\nArchitecture rules:\n'+architecture_rules(ctx)
        answer=ctx.call(prompt,role='reviewer',reviewer=reviewer)
        try:
            verdict=json.loads(answer.strip().removeprefix('```json').removesuffix('```').strip())
            if verdict['verdict'] not in ('pass','reject'):
                raise ValueError()
        except (KeyError,ValueError,TypeError):
            raise ValueError('Reviewer returned an invalid verdict') from None
        return verdict

    def _gate(self,ctx,result):
        cfg=ctx.config['phases'][ctx.phase]['gate']
        mode=cfg['mode']
        feedback=None
        findings=False
        if mode in ('agent','hybrid'):
            for reviewer in cfg['reviewers'] or ['judge']:
                verdict=self._review_output(ctx,result,reviewer)
                findings=findings or bool(verdict.get('findings'))
                if verdict['verdict']=='reject':
                    feedback=str(verdict.get('feedback') or 'Reviewer rejected this output')
                    break
        if feedback is None and mode in ('human','hybrid') and (
            ctx.phase!='architect' or cfg.get('human_condition','always')=='always' or findings or mode=='human'):
            d=ctx.ask('gate','Accept output from '+ctx.phase+'?', ['accept','reject'],{'result':result})
            if d['action']=='reject':
                feedback=d['args'].get('feedback') or 'Human rejected this output'
        return feedback

    def _rejected(self,ctx,feedback):
        step=ctx.item
        if ctx.phase=='review':
            ctx.state['clean'][ctx.sid]=0
        cfg=ctx.config['phases'][ctx.phase]['gate']
        left=step.get('retries',cfg['max_retries'])
        result=step['result']
        if left:
            return [item(ctx.phase,ctx.sid,feedback=feedback,retries=left-1)]
        actions=['accept','extend']
        if ctx.phase=='plan':
            actions+=['edit_accept','edit_review']
        d=ctx.ask('attempt_limit','Phase retry limit reached.',actions,
                  {'text':result.get('text',''),'feedback':feedback,'default_attempts':max(1,cfg['max_retries'])})
        args=d['args']
        if d['action']=='extend':
            count=args.get('attempts',max(1,cfg['max_retries']))
            return [item(ctx.phase,ctx.sid,retries=count-1,feedback=feedback+'\nPrevious output:\n'+dump(result))]
        if d['action'].startswith('edit_'):
            ctx.artifact('plan.md',args['text'])
            updated={'text':args['text']}
            next_attempt=item('plan',ctx.sid,result=updated,retries=0) if d['action']=='edit_review' else None
            step['result']=updated
            for output in ctx.state['results']:
                if output['attempt_id']==step['id']:
                    output['result']=updated
                    if next_attempt:
                        output['attempt_id']=next_attempt['id']
            if next_attempt:
                return [next_attempt]
        return None

    def _correction(self,ctx,feedback):
        s=ctx.state
        initial=ctx.config['phases']['build']['settings']['max_corrections']
        left=s['counts'].get(ctx.sid,initial)
        start='build'
        if left<=0:
            actions=['extend']+(['architect'] if 'architect' in s['phases'] else [])
            d=ctx.ask('correction_limit','Correction allowance exhausted.',actions,
                      {'default_attempts':initial,'feedback':feedback})
            if d['action']=='architect':
                start='architect'
                left=initial
            else:
                left=d['args'].get('attempts',max(1,initial))
        s['counts'][ctx.sid]=max(0,left-1)
        s['clean'][ctx.sid]=0
        # Replace only the remainder of this story's cycle.
        while len(s['queue'])>1 and s['queue'][1]['story_id']==ctx.sid:
            del s['queue'][1]
        phases=s['phases']
        selected=[p for p in phases[phases.index(start):] if p not in ('approve',)]
        return [item(p,ctx.sid,feedback=feedback) for p in selected]

    def _approve(self,ctx):
        s=ctx.state
        settings=ctx.config['phases']['approve']['settings']
        reasons = [signal for signal in s['signals'] if signal in settings['triggers']]
        if not s.get('rework') and settings['condition']=='any_trigger' and not reasons:
            return []
        phases=[p for p in s['phases'] if p in ('enrich','architect','plan','build')]
        ids=[story['id'] for story in s['stories']]
        details={'phases':phases,'stories':ids,'reasons':reasons,'results':s['results']}
        gate=ctx.config['phases']['approve']['gate']
        recommendations=[]
        # A recorded final decision also covers approvals opened by older engines.
        # Never dispatch a reviewer after the person has answered this attempt.
        if gate['mode'] in ('agent','hybrid') and not ctx.item.get('answers'):
            for reviewer in gate['reviewers'] or ['judge']:
                verdict=self._review_output(ctx,details,reviewer)
                reason=verdict.get('feedback')
                if not isinstance(reason,str) or not reason.strip():
                    raise ValueError('Approval recommendation from '+reviewer+' needs a reason in feedback')
                recommendations.append({
                    'reviewer':reviewer,
                    'model':gate['reviewer_models'].get(reviewer) or gate['model'],
                    'verdict':verdict['verdict'],
                    'feedback':reason.strip(),
                })
        details['recommendations']=recommendations
        d=ctx.ask('approve','Accept the combined result of all stories?', ['accept','rework'],details)
        if d['action']=='accept':
            return []
        args=d['args']
        targets=args.get('story_ids',ids)
        phase=args.get('phase','build')
        steps=[]
        for sid in targets:
            start=args.get('return_phases',{}).get(sid,phase)
            steps.extend(item(p,sid,feedback=args.get('feedback','')) for p in s['phases'][s['phases'].index(start):]
                         if p!='approve')
            s['counts'].pop(sid,None)
            s['clean'].pop(sid,None)
            s['review_choice'].pop(sid,None)
        s['rework']=True
        return steps+[item('approve')]

def _validate(d,action,args):
    details=d['details']
    if action=='answer' or action.startswith('edit'):
        key='answer' if action=='answer' else 'text'
        if not isinstance(args.get(key),str) or not args[key].strip():
            raise ValueError('Missing '+key)
        if d['kind']=='hierarchy':
            from .engine_hierarchy import validate_hierarchy
            validate_hierarchy(json.loads(args[key]))
    if action=='extend':
        n=args.get('attempts',max(1,details.get('default_attempts',1)))
        if type(n) is not int or n<1:
            raise ValueError('Additional attempts must be positive')
    if action=='rework':
        ids=args.get('story_ids',details['stories'])
        if not isinstance(ids,list) or not ids or any(i not in details['stories'] for i in ids) or len(set(ids))!=len(ids):
            raise ValueError('Select stories from the current run')
        routes=args.get('return_phases',{})
        if not isinstance(routes,dict) or any(k not in ids or v not in details['phases'] for k,v in routes.items()):
            raise ValueError('Invalid per-story return phase')
        if args.get('phase','build') not in details['phases']:
            raise ValueError('Return phase was disabled at launch')
