"""Execution context scoped to one phase attempt."""
import hashlib
import json
import os
import tempfile
from functools import partial
from pathlib import Path
from .codex import public_message, run_codex
from .model_context import compose, describe, model_parameters, Prompt, part
from . import session_documents
from .attempts import recommendations
from .pi_runner import PiRunner, PiTimeout, pi_limits, pi_tools
from .engine_storage import dump, now, record, tx, uid
from .git_ops import check_run_workspace, WorkspaceChanged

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

    def check_workspace(self, *, capture=False, binding_only=False):
        if 'build' not in self.state['phases']:
            return
        expected = self.state.get('snapshot')
        current = check_run_workspace(self.engine.store, self.task['id'], self.run_id, self.workspace,
                                      snapshot=capture or (expected is not None and not binding_only))
        if capture:
            self.state['snapshot'] = current
        elif not binding_only and expected != current:
            raise WorkspaceChanged()

    def check_phase_workspace(self):
        state = self.state
        if 'build' not in state['phases']:
            return
        if self.phase == 'complete' and state.get('commit_message') and self.config['completion']['auto_commit']:
            # Recovery may be after update-ref. Delivery validates the marker, parent and tree.
            return
        if self.item.get('capture_changes'):
            self.check_workspace(capture=True)
            self.item.pop('capture_changes')
            self.checkpoint('workspace_recaptured', state['snapshot'])
        else:
            self.check_workspace()
        if self.phase in ('verify','review','approve','complete') and not state.get('snapshot'):
            raise WorkspaceChanged()
        # All stories share a checkout. Reuse the last successful Verify only for that exact tree.
        if (self.phase in ('approve','complete') and 'verify' in state['phases']
                and state.get('verified_snapshot') != state['snapshot']):
            raise WorkspaceChanged()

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
        details = dict(details or {})
        if self.state.get('snapshot'):
            details['snapshot'] = self.state['snapshot']
        self.engine._wait(self, key, kind, prompt, actions, details)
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

    def call(self, prompt, role='executor', writable=False, reviewer=None, *, stage=None):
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
        pack = self.read('context_pack.md')
        if self.story and self.state['hierarchical'] and phase in ('build','verify','review','test_first') and not pack:
            raise ValueError('Missing required context_pack.md for story ' + self.sid)
        tool_enabled = bool(self.engine.browser and self.sid and phase == 'build' and
                            cfg['settings'].get('browser_tool') and role == 'executor')
        files = {'context_pack.md': pack}
        if phase == "plan" and (reviewer == "judge" or stage == "decomposition"):
            files["architecture.md"] = self.read("architecture.md")
        if phase in ('test_first','build','verify','review'):
            files.update({name:self.read(name) for name in ('plan.md','architecture.md')})
        if stage in ("test_recovery","build_recovery","command"):
            # The original artifacts are still available through read_artifact.
            files = {}
        feedback = self.item.get("feedback", "")
        if stage in ("classification", "decomposition", "command"):
            feedback = ""
        if self.sid and stage not in ("classification", "command", "synthesis", "briefing"):
            # The executor and the reviewer must evaluate the same approved scope.
            resolution = self.state.get("story_decisions", {}).get(self.sid,{}).get("note")
            retry_note = self.item.get("build_retry_note") if phase == "build" else None
            if resolution or retry_note:
                layers = list(prompt.parts) if isinstance(prompt, Prompt) else [
                    part("Задание ревьюеру" if reviewer else "Задание", phase, prompt)]
                if resolution:
                    layers.append(part("Решение пользователя", "Согласование Story", "Owner decision for this Story: "+resolution))
                if retry_note:
                    layers.append(part("Комментарий к повтору", "Build",
                        "Reported observations before this retry. Check applicability to the current files. "
                        "They do not grant approval or replace Verify.\n"+retry_note))
                prompt = Prompt(layers)
        if role == "executor" and stage not in ("classification", "command", "synthesis", "briefing"):
            notes = recommendations(self)
            if notes:
                layers = prompt.parts if isinstance(prompt, Prompt) else [part("Задание", phase, prompt)]
                prompt = Prompt([*layers, part("Рекомендации проверки", "Review", "Advisory only. Preserve original requirements.\n" + notes)])
        if self.task.get("base_sha") and phase in ("enrich", "architect", "plan") and stage not in ("briefing","synthesis"):
            from subprocess import run
            head = run(["git","rev-parse","HEAD"], cwd=self.workspace, capture_output=True, timeout=10)
            status = run(["git","status","--porcelain","--untracked-files=normal"], cwd=self.workspace,
                         capture_output=True, timeout=10)
            if head.returncode == status.returncode == 0:
                layers = prompt.parts if isinstance(prompt, Prompt) else [part("Задание", phase, prompt)]
                evidence = f"Git base={self.task['base_sha']} HEAD={head.stdout.decode().strip()} dirty={bool(status.stdout)}"
                prompt = Prompt([*layers, part("Состояние Git", "Composer", evidence)])
        body, model = compose(self.config, self.state['prompts'], self.phase, self.task, self.story,
                              files, prompt, role=role, reviewer=reviewer,
                              feedback=feedback, browser=tool_enabled)
        recipient = body.assembly["recipient"]
        if stage is None:
            stage = "gate" if recipient.startswith("gate:") else "review" if reviewer else self.phase
        for turn in range(25):
            turn_key = key + '/' + str(turn)
            if turn_key not in cache:
                self.dispatch(body, role, model, writable, reviewer, turn_key, recipient, turn > 0, stage)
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

    def dispatch(self, prompt, role, model, writable, reviewer, turn_key=None, recipient="executor", continuation=False, stage=None):
        self.engine.before_operation(self)
        policy = self.state.get("brief_policy") if self.phase=="enrich" else None
        if policy:
            with tx(self.engine.store) as db:
                used, elapsed = db.execute("""SELECT COALESCE(SUM(input_tokens+output_tokens),0),
                    COALESCE(SUM((julianday(finished_at)-julianday(started_at))*86400),0)
                    FROM calls WHERE run_id=? AND phase='enrich'""",(self.run_id,)).fetchone()
            blocks = max(used//policy["tokens"],int(elapsed)//policy["seconds"])
            if blocks>self.state.get("brief_extension",0):
                self.ask("brief_budget",f"Enrich · использовано {used} токенов за {int(elapsed)} с. Продлить бюджет?",
                         ["continue"], {"tokens":policy["tokens"],"seconds":policy["seconds"]})
                self.state["brief_extension"]=blocks
        if writable:
            self.check_workspace(binding_only=True)
        model = model or self.state.get('default_model')
        options = model_parameters(self.config, self.phase, recipient, model)
        if stage in ("test_recovery","build_recovery","command"):
            options = dict(options, session="fresh")
        if stage == "build_recovery":
            options["recovering"] = True
        if self.item.pop("fresh_after_timeout",False):
            options = dict(options, session="fresh")
        if stage == "synthesis" and self.state.get("brief_policy"):
            options=dict(options,disabled_tools=["read","ls","find","grep","read_artifact","project_diff"])
        runner = self.engine.runner
        streams_events = isinstance(runner, PiRunner) or (runner.func if isinstance(runner, partial) else runner) is run_codex
        using_pi = isinstance(runner, PiRunner) and (model or '').startswith('pi/')
        with_diff = using_pi and stage != 'command' and 'build' in self.state['phases'] and self.phase in ('build','verify','review','approve')
        checks = ()
        if (using_pi and writable and self.phase == "build" and role == "executor" and not reviewer
                and "verify" in self.state["phases"] and "run_check" not in options.get("disabled_tools", ())):
            from .build_checks import purposes, run_check
            checks = purposes(self.config)
        sessions = self.state['sessions']
        if (model or '').startswith('pi/'):
            # Never send another model's private session transcript to a new endpoint.
            sessions = self.state.setdefault('pi_sessions', {}).setdefault(model, {})
        session_key = self.sid if self.sid and role == 'executor' else None
        if options.get("session") == "continue" and not session_key:
            sessions = self.state.setdefault("recipient_sessions", {})
            session_key = dump([model, self.sid, self.phase, recipient])
        # A browser observation belongs to the same turn, even in fresh mode.
        previous = sessions.get(session_key,{}) if session_key else {}
        if options.get("session") == "fresh":
            sessions = self.item.setdefault("isolated_sessions", {})
            session_key = turn_key.rsplit("/", 1)[0] if turn_key else None
            previous = sessions.get(session_key, {}) if continuation else {}
        paths = self.state.get('artifacts', {})
        available = {**paths.get('', {}), **paths.get(self.sid, {})}
        reuse = (self.sid and role == "executor" and not reviewer and not continuation
                 and self.phase in ("test_first", "build", "verify") and options.get("session") != "fresh"
                 and (not using_pi or "read_artifact" not in options.get("disabled_tools", ())))
        history = set()
        if reuse and streams_events:
            history = session_documents.verified_history(
                previous, self.workspace, runner.home if using_pi else None, model, prompt)
            if history is None:
                previous = {}
        prompt, delivery, documents = session_documents.prepare(
            prompt, previous, available, history or set(), pi=using_pi)
        call_id = uid()
        with tx(self.engine.store) as db:
            db.execute("""INSERT INTO calls(call_id,run_id,task_id,project_id,story_id,phase,role,model,
                session_id,status,started_at,agent,attempt_id) VALUES(?,?,?,?,?,?,?,?,?,'running',?,?,?)""",
                (call_id,self.run_id,self.task['id'],self.task['project_id'],self.sid,self.phase,role,
                 model,previous.get('session_id'),now(),reviewer or role,self.item['id']))
            if writable:
                self.item['pending_write'] = call_id
            artifacts = set(available)
            if self.phase != "enrich" and self.state.get("filtered_brief"):
                # The original transcript and decisions remain available in the owner's audit.
                artifacts.difference_update(("brief.md", "questions.json", "scope-decisions.json"))
            if stage == "command":
                artifacts.clear()
            request = describe(prompt, artifacts, bool(previous.get('session_id')))
            if delivery:
                request["documents"] = delivery
            if history is None:
                request["session_restored"] = True
            self.item.update(active_stage=stage or self.phase, active_reviewer=reviewer)
            self.item["activity"]={"can_interrupt":using_pi and not writable, **(pi_limits(options) if using_pi else {})}
            if using_pi:
                request["limits"] = pi_limits(options)
                self.item["activity"]["resumes"] = self.item.get("timeout_resumes",0)
            request.update(stage=stage or self.phase, recipient=recipient, parameters=options, runtime="pi" if using_pi else "cli")
            if stage=="synthesis" and self.item.get("summary_ids"):
                request["summary_ids"]=self.item["summary_ids"]
            if self.item.get("revision_of"):
                request["revision_of"] = self.item["revision_of"]
            if using_pi:
                request['tools'] = pi_tools(writable, with_diff, artifacts,options.get("disabled_tools", ()),checks)
            record(db,self.run_id,self.state,'call_started',{'call_id':call_id,'role':role,
                   'reviewer':reviewer,'model':model,'request':request})
        kwargs = dict(workspace=self.workspace,prompt=str(prompt),model=model,session_id=previous.get('session_id'),
                      writable=writable)
        if previous.get('session_usage'):
            kwargs['previous_usage'] = previous['session_usage']
        def log_entry(db, kind, payload):
            db.execute("""INSERT INTO events(run_id,task_id,story_id,phase,kind,payload,created_at)
                       VALUES(?,?,?,?,?,?,?)""", (self.run_id, self.task['id'], self.sid, self.phase,
                       kind, dump(dict(payload, call_id=call_id)), now()))

        def on_event(kind, payload):
            if stage == "command" and kind in ("agent_message", "command_started", "command_finished"):
                return  # Do not publish unvalidated command arguments.
            # A log entry is independent of execution state and decision revisions.
            with tx(self.engine.store) as db:
                log_entry(db, kind, payload)

        if checks:
            def check(args):
                def snapshot():
                    return check_run_workspace(self.engine.store, self.task["id"], self.run_id,
                                               self.workspace, snapshot=True)
                before = snapshot()
                result = run_check(self, args)
                metadata = {k:v for k,v in result.items() if k in ("purpose","project","exit_code","status")}
                if result.get("status") in ("passed", "failed"):
                    metadata.update(snapshot=before, files=result["files"])
                    after = snapshot()
                    if after != before:
                        metadata["after"] = after
                    # Keep redacted excerpts in the private evidence, never in the event stream.
                    records = self.data.setdefault("build_checks", [])
                    records.append(dict(metadata, output_tail=result["output"][-400:]))
                label = " · ".join(str(metadata[k]) for k in ("purpose","project","status") if k in metadata)
                on_event("agent_message", {"text":"Pi · run_check · " + label, "check":metadata})
                return result
            on_event.run_check = check
            on_event.checks = checks
        if using_pi and not writable:
            on_event.register_cancel = lambda callback: self.engine.cancellations.update({self.run_id: callback})
        if streams_events:
            kwargs['on_event'] = on_event
            if options:
                kwargs['parameters'] = options
        try:
            if using_pi:
                # Only named outputs of this run and Story, never the internal run directory.
                kwargs['artifacts'] = {name: self.read(name) for name in artifacts}
                if with_diff:
                    from .git_ops import task_diff
                    def current_diff():
                        data = task_diff(self.engine.store, self.task['id'], run_id=self.run_id)
                        if not data["available"]:
                            raise ValueError("Project diff unavailable")
                        return data["diff"]
                    on_event.project_diff = current_diff
                    kwargs['diff'] = ""  # bridge requests the current tree on each tool call
            result = runner(**kwargs)
            if stage=="command" and result.get("status")=="ok":
                from .check_safety import validate_args
                from .phase_quality import _object
                try:
                    validate_args(_object(result["text"]).get("argv"))
                except (ValueError,TypeError):
                    result = {"status":"failed", "error":"Не удалось проверить команду. Уберите секреты и проверьте формат argv."}
        except Exception as exc:
            if using_pi:
                result = dict(status="failed", error="Сбой локального процесса Pi SDK.",
                              write_started=writable, pi={"diagnostics":[{"kind":"process"}]})
            else:
                result = {'status':'failed','error':str(exc)}
        finally:
            if using_pi:
                self.engine.cancellations.pop(self.run_id, None)
        ok = result.get('status') == 'ok'
        unsafe_retry = using_pi and writable and not ok and result.get("write_started")
        if unsafe_retry:
            result["error"] += " Началась запись файлов. Проверьте изменения перед новым запуском."
        if ok and writable:
            self.check_workspace(capture=True)
        with tx(self.engine.store) as db:
            message = public_message(result.get('text'))
            if ok and not streams_events and message:
                log_entry(db, 'agent_message', message)
            # Keep full responses with the private, explicitly requested context only.
            if using_pi and result.get("pi"):
                request["pi"] = result["pi"]
            elif not using_pi and result.get("cli"):
                request["cli"] = result["cli"]
            if message:
                request["response"] = result["text"]
            elif result.get("text"):
                request["browser_action"] = True
            if result.get("error"):
                request["error"] = result["error"]
            db.execute("""UPDATE events SET payload=json_set(payload,'$.request',json(?))
                       WHERE run_id=? AND kind='call_started' AND json_extract(payload,'$.call_id')=?""",
                       (dump(request),self.run_id,call_id))
            db.execute("""UPDATE calls SET status=?,error=?,session_id=?,input_tokens=?,cached_input_tokens=?,
                output_tokens=?,finished_at=?,model=COALESCE(?,model) WHERE call_id=?""",(
                result['status'],result.get('error'),result.get('session_id'),result.get('input_tokens'),
                result.get('cached_input_tokens'),result.get('output_tokens'),now(),result.get('model'),call_id))
            snapshot = request.get("pi") or request.get("cli") or {}
            if ok:
                if turn_key is not None:
                    self.item.setdefault('calls', {})[turn_key] = result['text']
                if session_key:
                    sessions[session_key] = session_documents.receipt(result, model, documents, snapshot, prompt)
            if not unsafe_retry:
                self.item.pop('pending_write', None)
            completed = {"call_id":call_id}
            if reviewer and ok:
                try:
                    verdict = json.loads(result["text"].strip().removeprefix("```json").removesuffix("```").strip())
                except (ValueError, KeyError, AttributeError):
                    verdict = None
                if isinstance(verdict,dict) and verdict.get("verdict") in ("pass","reject"):
                    completed["verdict"] = verdict["verdict"]
            # Live Log receives counters only. Prompt and response stay in the private inspector.
            counts = snapshot.get("usage")
            if isinstance(counts, list):
                counts = counts[-1] if counts else None
            if isinstance(counts, dict):
                metrics = {k:counts[k] for k in ("input_tokens","cached_input_tokens","output_tokens")
                           if type(counts.get(k)) is int and counts[k] >= 0}
                if type(snapshot.get("context_window")) is int:
                    metrics["context_window"] = snapshot["context_window"]
                if metrics.get("input_tokens"):
                    completed["context_usage"] = metrics
            record(db,self.run_id,self.state,'call_completed',completed)
        if not ok:
            if using_pi and result.get("deadline") in ("idle","total"):
                raise PiTimeout(result["error"])
            raise RuntimeError(result.get('error') or 'Codex failed')
        return result['text']
