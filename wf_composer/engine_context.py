"""Execution context scoped to one phase attempt."""
import hashlib
import json
import os
import tempfile
from functools import partial
from pathlib import Path
from .codex import public_message, run_codex
from .engine_storage import dump, now, record, tx, uid

class Suspend(Exception):
    """The decision is durable and the worker may exit."""

class RunContext:
    def __init__(self, engine, row, state):
        self.engine, self.state = engine, state
        self.run_id = row['run_id']
        self.workspace = Path(row['workspace'])
        self.project_root = Path(state['project_root'])
        self.config = json.loads(row['config_json'])
        self.task = state['task']
        self.item = state['queue'][0]
        self.phase = self.item['phase']
        self.sid = self.item['story_id']
        self.story = next((s for s in state['stories'] if s['id'] == self.sid), None)
        self.commands = state['commands']
        self.data = self.item.setdefault('data', {})
        self.indices = {}
        self.last_call = None
        self.item.pop("bad_call", None)

    def checkpoint(self, kind='checkpoint', payload=None):
        with tx(self.engine.store) as db:
            record(db,self.run_id,self.state,kind,payload)

    def key(self, category, value):
        key = category + ':' + hashlib.sha256(value.encode()).hexdigest()
        index = self.indices.get(key, 0)
        self.indices[key] = index + 1
        return f'{key}:{index}'

    def ask(self, kind, prompt, actions, details=None):
        key = self.key('ask', kind + prompt)
        answer = self.item.get('answers', {}).get(key)
        if answer:
            return answer
        self.engine._wait(self, key, kind, prompt, actions, details or {})
        raise Suspend()

    def paths(self):
        return self.state['artifacts'].setdefault(self.sid or '', {})

    def safe_path(self, rel):
        path = (self.workspace / rel).resolve()
        if not path.is_relative_to(self.workspace.resolve()) or path == self.workspace:
            raise ValueError('Artifact outside workspace')
        return path

    def artifact(self, name, text):
        if Path(name).name != name or ':' in name or name in ('.','..'):
            raise ValueError('Expected an artifact filename')
        root = Path('.wf-composer','runs',self.run_id)
        scope = hashlib.sha256(self.sid.encode()).hexdigest()[:20] if self.sid else 'task'
        rel = root / scope / self.item['id'] / name if name != 'summary_report.md' else root / name
        path = self.safe_path(rel)
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as out:
            temp = out.name
            out.write(text)
        try:
            os.replace(temp,path)
        finally:
            Path(temp).unlink(missing_ok=True)
        self.paths()[name] = rel.as_posix()
        self.checkpoint('artifact', {'name': name,'path': rel.as_posix()})
        return rel.as_posix()

    def read(self, name):
        self.item.pop("bad_call", None)
        rel = self.paths().get(name) or self.state['artifacts'].get('',{}).get(name)
        if rel:
            path = self.safe_path(rel)
            return path.read_text(encoding='utf-8') if path.is_file() else ''
        if name == 'context_pack.md':
            for base in (self.workspace,self.project_root):
                for candidate in (base / '.wf-composer' / name, base / name):
                    if candidate.resolve().is_relative_to(base.resolve()) and candidate.is_file():
                        return candidate.read_text(encoding='utf-8')
        return ''

    def call(self, prompt, role='executor', writable=False, reviewer=None):
        key = self.key('call',role + (reviewer or '') + prompt)
        cache = self.item.setdefault('calls',{})
        self.item.pop("bad_call", None)
        self.last_call = key
        if key in cache:
            if not writable:
                self.item["bad_call"] = key
            return cache[key]
        phase = self.phase if self.phase in self.config['phases'] else 'build'
        cfg = self.config['phases'][phase]
        model = (cfg['gate'].get('reviewer_models', {}).get(reviewer) or cfg['gate']['model']) if role == 'reviewer' else cfg['model']
        pack = self.read('context_pack.md')
        if self.story and self.state['hierarchical'] and phase in ('build','verify','review','test_first') and not pack:
            raise ValueError('Missing required context_pack.md for story ' + self.sid)
        prompts = self.state['prompts'].get(phase, {})
        selected = prompts.get('reviewer:' + reviewer) if role == 'reviewer' and reviewer else None
        instruction = (selected or prompts.get(role, {})).get('text', '')
        parts = [instruction, 'Task: ' + self.task['prompt']]
        if self.story:
            parts.extend(['Current story: ' + dump(self.story), pack])
        if phase in ('test_first','build','verify','review'):
            parts += [self.read('plan.md'), self.read('architecture.md')]
        parts.extend([self.item.get('feedback',''),prompt])
        tool_enabled = bool(self.engine.browser and self.sid and phase == 'build' and
                            cfg['settings'].get('browser_tool') and role == 'executor')
        if tool_enabled:
            parts.append('For an allowed documentation or application UI action, return only JSON, '
                'for example {"browser_use":{"op":"read","target":"app","selector":"h1"}}. '
                'Always include op and target (docs or app). Add only the fields for this operation: '
                'navigate takes url, read/inspect/click take selector, fill takes selector and value. '
                'Documentation supports navigate/read/inspect. Wait for the result before continuing. '
                'Otherwise return your normal result.')
        body = '\n\n'.join(filter(None,parts))
        for turn in range(25):
            turn_key = key + '/' + str(turn)
            if turn_key not in cache:
                self.dispatch(body, role, model, writable, reviewer, turn_key)
            reply = cache[turn_key]
            action = None
            if tool_enabled:
                try:
                    parsed = json.loads(reply)
                    action = parsed.get('browser_use') if isinstance(parsed,dict) else None
                except ValueError:
                    pass
            if action is None:
                if not writable:
                    self.item['bad_call'] = key
                cache[key] = reply
                return reply
            action_id = self.item['id'] + hashlib.sha256(turn_key.encode()).hexdigest()[:20]
            result = self.engine.browser.browser_use(self.run_id, self.sid, action_id, action)
            if result['status'] == 'running':
                raise ValueError('Browser action outcome is unknown: ' + action_id)
            if result['status'] == 'interrupted':
                answer = self.ask('browser_interrupted',
                    'Inspect the application and describe the observed outcome of interrupted action '
                    + action_id, ['answer'], {'action': result})
                result = dict(result, observation=answer['args']['answer'])
            body = 'Browser action result: ' + dump(result) + '\nContinue the original assignment.'
        raise ValueError('Browser action limit reached')

    def dispatch(self, prompt, role, model, writable, reviewer, turn_key=None):
        sessions = self.state['sessions']
        session_key = self.sid if self.sid and role == 'executor' else None
        previous = sessions.get(session_key,{}) if session_key else {}
        call_id = uid()
        with tx(self.engine.store) as db:
            db.execute("""INSERT INTO calls(call_id,run_id,task_id,project_id,story_id,phase,role,model,
                session_id,status,started_at,agent,attempt_id) VALUES(?,?,?,?,?,?,?,?,?,'running',?,?,?)""",
                (call_id,self.run_id,self.task['id'],self.task['project_id'],self.sid,self.phase,role,
                 model,previous.get('session_id'),now(),reviewer or role,self.item['id']))
            if writable:
                self.item['pending_write'] = call_id
            record(db,self.run_id,self.state,'call_started',{'call_id':call_id,'role':role,'reviewer':reviewer,'model':model})
        kwargs = dict(workspace=self.workspace,prompt=prompt,model=model,session_id=previous.get('session_id'),
                      writable=writable)
        if previous.get('session_usage'):
            kwargs['previous_usage'] = previous['session_usage']
        def log_entry(db, kind, payload):
            db.execute("""INSERT INTO events(run_id,task_id,story_id,phase,kind,payload,created_at)
                       VALUES(?,?,?,?,?,?,?)""", (self.run_id, self.task['id'], self.sid, self.phase,
                       kind, dump(dict(payload, call_id=call_id)), now()))

        def on_event(kind, payload):
            # A log entry is independent of execution state and decision revisions.
            with tx(self.engine.store) as db:
                log_entry(db, kind, payload)

        runner = self.engine.runner
        streams_events = (runner.func if isinstance(runner, partial) else runner) is run_codex
        if streams_events:
            kwargs['on_event'] = on_event
        try:
            result = runner(**kwargs)
        except Exception as exc:
            result = {'status':'failed','error':str(exc)}
        ok = result.get('status') == 'ok'
        with tx(self.engine.store) as db:
            if ok and not streams_events:
                message = public_message(result.get('text'))
                if message:
                    log_entry(db, 'agent_message', message)
            db.execute("""UPDATE calls SET status=?,error=?,session_id=?,input_tokens=?,cached_input_tokens=?,
                output_tokens=?,finished_at=?,model=COALESCE(?,model) WHERE call_id=?""",(
                result['status'],result.get('error'),result.get('session_id'),result.get('input_tokens'),
                result.get('cached_input_tokens'),result.get('output_tokens'),now(),result.get('model'),call_id))
            if ok:
                if turn_key is not None:
                    self.item.setdefault('calls', {})[turn_key] = result['text']
                if session_key:
                    sessions[session_key] = {k:result.get(k) for k in ('session_id','session_usage')}
            self.item.pop('pending_write', None)
            record(db,self.run_id,self.state,'call_completed',{'call_id':call_id})
        if not ok:
            raise RuntimeError(result.get('error') or 'Codex failed')
        return result['text']
