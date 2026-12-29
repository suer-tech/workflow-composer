"""Execution context scoped to one phase attempt."""
import hashlib
import json
import os
import tempfile
from functools import partial
from pathlib import Path
from .codex import public_message, run_codex
from .model_context import compose, describe, model_parameters, Prompt, part, shared_enrich, stage_documents
from . import knowledge, ocr_tools, review_tools, session_documents, journal_tools
from .attempts import recommendations
from .pi_runner import PiRunner, PiTimeout, PiContextInterrupted, pi_limits, pi_tools
from .engine_storage import dump, now, record, tx, uid
from .git_ops import check_run_workspace, WorkspaceChanged


def git_evidence(workspace, base):
    """A phase writing its own artifacts must not suggest a changed project to the next agent."""
    from subprocess import run
    head = run(["git","rev-parse","HEAD"], cwd=workspace, capture_output=True, timeout=10)
    status = run(["git","status","--porcelain","--untracked-files=normal","--",".",
                  ":(exclude,top).wf-composer/runs/**"], cwd=workspace, capture_output=True, timeout=10)
    if head.returncode == status.returncode == 0:
        return f"Git base={base} HEAD={head.stdout.decode().strip()} dirty={bool(status.stdout)}"
    return ""


def enrich_layers(prompt):
    return {p["label"]:session_documents.digest(p["text"]) for p in getattr(prompt, "parts", ())
            if p["label"] in ("Инструкция роли", "Задача", "Текст задачи", "Состояние Git",
                              "Сбор данных OCR", "Правила ответа", "Правила проекта",
                              "Предыдущие исправления", "Дополнительные свидетельства")}


def enrich_followup(prompt, previous, report):
    """Only omit unchanged inputs already sent to this exact executor session."""
    from .phase_content import ocr_report_text
    seen = previous.get("seen", {})
    diagnosis = ocr_report_text(report) if report and previous.get("ocr_history") else None
    parts = []
    for p in prompt.parts:
        if seen.get(p["label"]) == session_documents.digest(p["text"]):
            continue
        if (previous.get("ocr_history") and p["label"] == "Обработка OCR"
                and any(layer["label"] == "Доработка диагностики" for layer in prompt.parts)):
            # The original document is still in this exact executor session.
            continue
        if diagnosis and p["label"] == "Материалы Enrich":
            p = dict(p, text=p["text"].replace(diagnosis, "", 1).strip())
        parts.append(p)
    return Prompt(parts) or prompt


def _ocr_followup(body, name, args, result):
    # A resumed CLI session receives just the last part in dispatch(). Without a
    # session, retain the assignment and two adjacent responses for comparisons.
    parts = list(body.parts)
    previous = [i for i, p in enumerate(parts) if p["label"] == "Ответ OCR"]
    if len(previous) >= 2:
        del parts[previous[0]]
    reply = {"tool": name, "args": args if "error" not in result else {}, "result": result}
    return Prompt([*parts, part("Ответ OCR", name, dump(reply))])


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
        if 'build' not in self.state['phases'] and not self.state.get('isolated_tests'):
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
        # Windows can reject long names before even opening a new log. The attempt UUID
        # is already unique within this run. Keep the Story mapping and original filename.
        if os.name == "nt" and name != 'summary_report.md' and len(str(self.workspace / rel)) >= 248:
            rel = root / self.item["id"] / name
        path = self.safe_path(rel)
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as out:
            temp = out.name
            out.write(text)
        try:
            os.replace(temp,path)
        finally:
            Path(temp).unlink(missing_ok=True)
        from .story_journal import save_version
        version = save_version(self.engine.store, text)
        shared = name in ("environment.json", "dependencies.json") or name.startswith("environment-")
        target = self.state["artifacts"].setdefault("", {}) if shared or name == "intake.json" else self.paths()
        target[name] = rel.as_posix()
        if name == "test_paths.md":
            # Verify can attach measurements to the same path while Results is open.
            self.state.setdefault("map_versions", {})[self.sid or ""] = version
        self.checkpoint('artifact', {'name':name, 'path':rel.as_posix(), 'version':version,
                                     'attempt_id':self.item['id'], 'shared_environment':shared,
                                     'shared_intake':name == "intake.json"})
        return rel.as_posix()

    def read(self, name):
        self.item.pop("bad_call", None)
        common = self.state['artifacts'].get('',{})
        if name in ("environment.json", "dependencies.json") or name.startswith("environment-"):
            rel = common.get(name) or self.paths().get(name)
        else:
            rel = self.paths().get(name) or common.get(name)
        if rel:
            path = self.safe_path(rel)
            return path.read_text(encoding='utf-8') if path.is_file() else ''
        if name == 'context_pack.md':
            for base in (self.workspace,self.project_root):
                for candidate in (base / '.wf-composer' / name, base / name):
                    if candidate.resolve().is_relative_to(base.resolve()) and candidate.is_file():
                        return candidate.read_text(encoding='utf-8')
        return ''

    def call(self, prompt, role='executor', writable=False, reviewer=None, *, stage=None, clarify=None, attempt_ref=None):
        if clarify and writable:
            raise ValueError("Уточнение решения доступно только при чтении.")
        if attempt_ref:
            from .route_reasoning import reference
            prompt = Prompt([*prompt.parts, part("Основание пересмотра", "Composer", reference(self))])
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
                            cfg['settings'].get('browser_tool') and (reviewer or (role == 'executor' and writable)))
        files = {'context_pack.md': pack}
        if phase == "plan" and (reviewer or stage == "decomposition"):
            files["architecture.md"] = self.read("architecture.md")
        if phase in ('test_first','build','verify','review'):
            files.update({name:self.read(name) for name in ('plan.md','architecture.md')})
        for name, _ in stage_documents(self.phase, prompt, reviewer, stage):
            if name == "check-scope.json":
                # Never present a prior Story attempt's selection as evidence for a new tree.
                scope = self.read(name)
                if scope and json.loads(scope).get("snapshot") == self.state.get("snapshot"):
                    files[name] = scope
                continue
            if name == "verify.json":
                from .attempts import current_outputs
                from .verify_routing import compact
                verified = next((r["result"] for r in current_outputs(self.state)
                                 if r["phase"] == "verify" and r.get("story_id") == self.sid), None)
                source = verified or json.loads(self.read(name) or "{}")
                files[name] = dump(compact(source)) if source else ""
            else:
                files[name] = self.read(name)
        if phase in ("verify", "review") and self.story and stage != "command":
            files["changes.json"] = self.read("changes.json")
        if stage == "command":
            files = {}
        feedback = self.item.get("feedback", "")
        if stage in ("classification", "decomposition", "command"):
            feedback = ""
        if reviewer:
            from .findings import recheck_prompt
            prompt = recheck_prompt(self, prompt, reviewer, stage, feedback)
        if self.sid and stage not in ("classification", "command", "synthesis", "briefing", "environment_setup"):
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
        if role == "executor" and stage not in ("classification", "command", "synthesis", "briefing", "environment_setup"):
            included = ()
            if stage in ("route", "route_research") and any(
                    layer["label"] == "Проверка исходных данных" for layer in getattr(prompt, "parts", ())):
                included = [v.get("feedback") for v in self.item.get("reviews", ())]
            notes = recommendations(self, included=included)
            if notes:
                layers = prompt.parts if isinstance(prompt, Prompt) else [part("Задание", phase, prompt)]
                prompt = Prompt([*layers, part("Рекомендации проверки", "Review", "Advisory only. Preserve original requirements.\n" + notes)])
        if self.task.get("base_sha") and phase in ("enrich", "architect", "plan") and stage not in ("briefing","synthesis"):
            evidence = git_evidence(self.workspace, self.task["base_sha"])
            if evidence:
                layers = prompt.parts if isinstance(prompt, Prompt) else [part("Задание", phase, prompt)]
                prompt = Prompt([*layers, part("Состояние Git", "Composer", evidence)])
        self.intake_batch = None
        if self.state.get("factory") and self.phase!="complete" and stage not in ("environment_setup","command","classification","update_map","verify_scope"):
            from .factory_context import history_layers
            extra=history_layers(self)
            if extra:
                prompt=Prompt([*getattr(prompt,"parts",[part("Задание","Composer",str(prompt))]),*extra])
        access = review_tools.Access()
        reader = None
        if reviewer:
            from .model_context import role_model
            access = review_tools.access(self, self.state["phases"])
            gate = any(p["label"] == "Результат фазы" for p in getattr(prompt, "parts", ()))
            target = ("gate:" if gate else "reviewer:") + reviewer
            selected = role_model(cfg, reviewer) or self.state.get("default_model")
            disabled = model_parameters(self.config, self.phase, target, selected).get("disabled_tools", ())
            prompt = access.assignment(self, prompt, diagnosis=stage=="ocr_gate",
                                       pi=(selected or "").startswith("pi/"), disabled=disabled)
            if access.ocr:
                reader = ocr_tools.reviewer_reader(self, key, disabled)
        elif stage in ("route","route_research","incident_replay","verify_analysis","review_analysis","cause_analysis") or (phase=="enrich" and stage=="revision"):
            selected = cfg.get("model") or self.state.get("default_model")
            disabled = model_parameters(self.config, self.phase, "executor", selected).get("disabled_tools", ())
            access = review_tools.access(self, self.state["phases"], analysis=True)
            prompt = access.assignment(self, prompt, pi=(selected or "").startswith("pi/"), disabled=disabled)
            if access.ocr:
                reader = ocr_tools.reviewer_reader(self,key,disabled)
        elif stage in ("ocr_agent","independent") and not writable and hasattr(self, "ocr_reader"):
            reader = self.ocr_reader
        elif writable and role == "executor" and review_tools.executor_trace(self, self.state["phases"]):
            selected = cfg.get("model") or self.state.get("default_model")
            prompt = review_tools.trace_assignment(prompt, pi=(selected or "").startswith("pi/"))
            reader = review_tools.trace_reader(self, key)
        if writable and role == "executor" and not reviewer and self.phase in ("test_first","build") and "verify" in self.state["phases"]:
            prompt, access = review_tools.cli_build_checks(
                self.config, prompt, cfg.get("model") or self.state.get("default_model"))
        # A regular phase gate gets its stage name only after compose().
        if (phase == "enrich" and self.task.get("ocr_run_id")
                and (reviewer or stage in ("ocr_agent", "independent", "route", "route_research")
                     or stage == "research" and not shared_enrich(cfg))):
            from .ocr_gate import version_layer
            blocked = disabled if reviewer or stage in ("route", "route_research") else (
                cfg.get("model_options", {}).get("executor", {}).get("disabled_tools", ()))
            if not {"read", "get_trace"}.intersection(blocked) and (layer := version_layer(self)):
                prompt = Prompt([*getattr(prompt, "parts", [part("Задание", phase, prompt)]), layer])
        body, model = compose(self.config, self.state['prompts'], self.phase, self.task, self.story,
                              files, prompt, role=role, reviewer=reviewer,
                              feedback=feedback, browser=tool_enabled, stage=stage)
        if stage == "ocr_agent" and not shared_enrich(cfg):
            model = cfg["settings"].get("ocr_model") or model
        recipient = body.assembly["recipient"]
        if stage is None:
            stage = "gate" if recipient.startswith("gate:") else "review" if reviewer else self.phase
        disabled = model_parameters(self.config, self.phase, recipient, model or self.state.get("default_model")).get("disabled_tools", ())
        kb = not writable and "read_knowledge" not in disabled and knowledge.tool_enabled(self,body)
        drafts = {} if access.scratch and not (model or self.state.get("default_model") or "").startswith("pi/") else None
        journal = journal_tools.for_run(self, stage, recipient)
        pi = (model or self.state.get("default_model") or "").startswith("pi/")
        body = journal_tools.assignment(body, journal, pi=pi, ctx=self)
        turn = other_turns = stalled = 0
        clarification_sent = False
        seen_ocr = set()
        while other_turns < 25:
            turn_key = key + '/' + str(turn)
            replayed = turn_key in cache
            if not replayed:
                self.dispatch(body, role, model, writable, reviewer, turn_key, recipient, turn > 0, stage,
                              access=access, review_reader=reader)
            reply = cache[turn_key]
            turn += 1
            other_turns += 1
            if (kb or reader or access.checks or drafts is not None or (journal and not pi)) and reply.strip().startswith(("{", "```")):
                from .phase_content import _json
                try:
                    query = _json(reply)
                except ValueError:
                    query = None
                if not isinstance(query, dict):
                    query = {}
                if journal and not pi and "story_tool" in query and set(query) <= {"story_tool","args"}:
                    def audit(kind, data):
                        if not replayed:
                            self.checkpoint(kind, dict(data, call_id=getattr(self,"_journal_call",None)))
                    result = journal_tools.handle(self, journal, query["story_tool"], query.get("args", {}),
                                                  stage=stage, agent=reviewer or role, emit=audit,
                                                  allowed=journal_tools.allowed_files(self,recipient))
                    body = Prompt([*body.parts, part("Ответ журнала","Composer",dump(result))])
                    continue
                if drafts is not None and set(query) == {"draft"}:
                    result = review_tools.draft(drafts, query["draft"])
                    body = Prompt([*body.parts, part("Ответ черновика", "Composer", dump(result))])
                    continue
                if reader and "ocr_tool" in query and set(query) <= {"ocr_tool","args"}:
                    name = query["ocr_tool"]
                    if name not in ocr_tools.NAMES or name in disabled or (writable and name != "get_model_calls"):
                        self.item["bad_call"] = turn_key
                        raise ValueError("Недоступный запрос инструмента OCR")
                    args = query.get("args", {})
                    result = reader(name, args)
                    if isinstance(reader, ocr_tools.Investigation):
                        self.state["ocr_refs"] = list(reader.refs)
                        self.data["ocr_limits"] = dict(refs=list(reader.refs), calls=reader.calls)
                    self.checkpoint("agent_message", {"text":"OCR · "+name, "tool":name, "ocr_read":reader.last_read})
                    # Distinct OCR pages don't consume the other tools' budget.
                    # Repeated lookups or error responses must still terminate.
                    other_turns -= 1
                    stalled += 1
                    if "error" not in result and isinstance(args, dict):
                        lookup = (name, json.dumps({"ref": 0, "page": 0, **args}, sort_keys=True))
                        if lookup not in seen_ocr and result.get("events") != [] and result.get("calls") != []:
                            seen_ocr.add(lookup)
                            stalled = 0
                    if stalled >= 3:
                        self.item["bad_call"] = turn_key
                        raise ValueError("Повторные запросы OCR не дали новых данных. Проверьте источник и параметры запроса.")
                    body = _ocr_followup(body, name, args, result)
                    continue
                if access.checks and "run_check" not in disabled and set(query) == {"run_check"}:
                    from .build_checks import reviewer_check, run_check
                    check = reviewer_check if reviewer or stage in ("incident_replay","verify_analysis","review_analysis") else run_check
                    result = check(self, query["run_check"], emit=getattr(self, "_check_event", None))
                    metadata = {k:v for k,v in result.items() if k in ("purpose","project","exit_code","status")}
                    result = journal_tools.check_evidence(self, result, metadata, journal)
                    self.checkpoint("agent_message", {"tool":"run_check", "text":"run_check · " + result["status"],
                                                      "check":metadata, "call_id":getattr(self, "_check_call", None)})
                    body = Prompt([*body.parts, part("Ответ run_check", "Composer", dump(result))])
                    continue
                if kb and set(query)=={"read_knowledge"}:
                    if other_turns > 12:
                        raise ValueError("Исчерпан лимит обращений к базе знаний")
                    topic = knowledge.read(self,{"id":query["read_knowledge"]})
                    self.checkpoint("agent_message",knowledge.read_event(topic))
                    body = Prompt([*body.parts,part("Ответ read_knowledge","База знаний",dump(topic))])
                    continue
            action = None
            if tool_enabled:
                try:
                    parsed = json.loads(reply)
                    action = parsed.get('browser_use') if isinstance(parsed,dict) else None
                except ValueError:
                    pass
            if action is None:
                # This is another turn of the same role/session, not a phase retry.
                # Replay reconstructs the question from the cached initial answer.
                if clarify and (question := clarify(reply)):
                    if clarification_sent:
                        self.item["bad_call"] = turn_key
                        raise ValueError("Обоснование повторного перехода не получено. " + question)
                    clarification_sent = True
                    body = Prompt([*body.parts, part("Предложенное решение", reviewer or self.phase, reply),
                                   part("Уточнение выбора фазы", "Composer", question)])
                    if not replayed:
                        self.checkpoint("agent_message", {"agent": reviewer or role, "stage": stage,
                                        "text": "Запрошено обоснование повторного перехода у того же агента."})
                    continue
                if not writable:
                    self.item['bad_call'] = key
                cache[key] = reply
                if self.state.get("factory"):
                    from .factory_context import delivered
                    delivered(self, key, role, stage)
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
            reply_part = part("Ответ браузера", "Composer", 'Browser action result: ' + dump(result) +
                              '\nContinue the original assignment.')
            body = Prompt([*body.parts,reply_part])
        raise ValueError('Composer tool request limit reached')

    def dispatch(self, prompt, role, model, writable, reviewer, turn_key=None, recipient="executor", continuation=False, stage=None, *,
                 access=review_tools.Access(), review_reader=None, restored=False):
        self.engine.before_operation(self)
        original_prompt = prompt
        if writable:
            self.check_workspace(binding_only=True)
        model = model or self.state.get('default_model')
        options = model_parameters(self.config, self.phase, recipient, model)
        if self.phase=="review" and self.state.get("factory",{}).get("ocr_proof"):
            options=dict(options,session="fresh")
        if stage in ("test_recovery","build_recovery","command","route_gate","update_map","verify_scope","incident_replay","verify_analysis","review_analysis") or (self.phase=="verify" and reviewer):
            options = dict(options, session="fresh")
        enrich = self.phase == "enrich" and role == "executor" and not reviewer
        shared = (enrich and options.get("session") == "continue"
                  and stage in ("ocr_agent", "briefing", "research", "knowledge", "cause_analysis"))
        # Keep panel members, synthesis and revision out of the investigation history.
        if enrich and not shared:
            options = dict(options, session="fresh")
        if stage == "build_recovery":
            options["recovering"] = True
        if self.item.pop("fresh_after_timeout",False) or self.item.pop("fresh_after_context",False):
            options = dict(options, session="fresh")
            if shared:
                self.item.pop("enrich_sessions", None)
                shared = False
        if stage == "synthesis" and self.state.get("brief_policy"):
            options=dict(options,disabled_tools=["read","ls","find","grep","read_artifact","project_diff"])
        runner = self.engine.runner
        streams_events = isinstance(runner, PiRunner) or (runner.func if isinstance(runner, partial) else runner) is run_codex
        using_pi = isinstance(runner, PiRunner) and (model or '').startswith('pi/')
        with_diff = using_pi and stage not in ('command','environment_setup') and 'build' in self.state['phases'] and (self.phase in ('build','verify','review','approve')
                     or (reviewer and self.phase == "test_first"))
        ocr_stage = stage in ("ocr_agent","independent") or (shared and stage == "research")
        ocr = getattr(self,"ocr_reader",None) if (enrich and ocr_stage and not writable
                and self.task.get("ocr_run_id")) else review_reader
        checks = ()
        if (using_pi and writable and self.phase in ("test_first","build") and role == "executor" and not reviewer
                and "verify" in self.state["phases"] and "run_check" not in options.get("disabled_tools", ())):
            from .build_checks import purposes, run_check
            checks = purposes(self.config)
        elif using_pi and access.checks and "run_check" not in options.get("disabled_tools", ()):
            checks = access.checks
        sessions = self.state['sessions']
        if (model or '').startswith('pi/'):
            # Never send another model's private session transcript to a new endpoint.
            sessions = self.state.setdefault('pi_sessions', {}).setdefault(model, {})
        session_key = self.sid if self.sid and role == 'executor' else None
        if shared:
            # One isolated history per phase attempt, including resumptions after a decision.
            sessions = self.item.setdefault("enrich_sessions", {})
            session_key = dump([model, recipient])
        elif options.get("session") == "continue" and not session_key:
            sessions = self.state.setdefault("recipient_sessions", {})
            session_key = dump([model, self.sid, self.phase, recipient])
        # Browser observations and rule lookups belong to the same turn, even in fresh mode.
        use_topics = (not writable and "read_knowledge" not in options.get("disabled_tools", ())
                      and knowledge.tool_enabled(self,prompt))
        previous = sessions.get(session_key,{}) if session_key else {}
        # Auto shares only the steps of this exact phase attempt. A return to Build
        # gets a new attempt ID even on the same Story and unchanged checkout.
        if not options.get("session") and previous.get("attempt_id") != self.item["id"]:
            previous = {}
        if options.get("session") == "fresh" or ((use_topics or reviewer) and not session_key):
            sessions = self.item.setdefault("isolated_sessions", {})
            session_key = turn_key.rsplit("/", 1)[0] if turn_key else None
            previous = sessions.get(session_key, {}) if continuation else {}
        if (previous.get("ocr_history") and role == "executor" and self.phase in ("test_first", "build")
                and not review_tools.executor_trace(self, self.state["phases"])):
            # A later phase may explicitly disallow reading the trace seen by the previous writer.
            previous = {}
        sensitive = stage == "ocr_agent" or bool(ocr) or previous.get("ocr_history", False)
        if (continuation and previous.get("session_id") and getattr(prompt,"parts",None)
                and prompt.parts[-1]["label"] in ("Ответ read_knowledge","Ответ OCR","Ответ браузера","Ответ run_check","Ответ черновика","Ответ журнала","Уточнение выбора фазы")):
            # The session already contains the assignment and all earlier lookup results.
            prompt = Prompt([prompt.parts[-1]])
        elif shared and previous.get("session_id"):
            prompt = enrich_followup(prompt, previous, self.data.get("ocr_report"))
        paths = self.state.get('artifacts', {})
        from .approval_evidence import aliases
        extra = aliases(self) if self.phase == "approve" else {}
        shared_files = paths.get('', {})
        available = {**shared_files, **paths.get(self.sid, {}), **extra}
        available.update({k:v for k,v in shared_files.items() if k in ("environment.json", "dependencies.json") or k.startswith("environment-")})
        if stage == "independent":
            available.clear()
        reuse = (self.sid and role == "executor" and not reviewer and not continuation
                 and self.phase in ("test_first", "build", "verify") and options.get("session") != "fresh"
                 and (not using_pi or "read_artifact" not in options.get("disabled_tools", ())))
        history = set()
        if reuse and streams_events:
            history = session_documents.verified_history(
                previous, self.workspace, runner.home if using_pi else None, model)
            if history is None:
                previous = {}
        prompt, delivery, documents = session_documents.prepare(
            prompt, previous, available, history or set(), pi=using_pi, reuse_inputs=bool(reuse))
        journal = journal_tools.for_run(self, stage, recipient)
        call_id = uid()
        self._journal_call = call_id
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
            if sensitive:
                request["parts"] = [dict(p, text="⟨Текст, поля и трассировка OCR скрыты⟩")
                                    if p["label"] in ("Обработка OCR","Ответ OCR") else p for p in request["parts"]]
            if self.state.get("factory"):
                from .factory_journal import fingerprint
                request["layer_ids"]=[dict(label=p.get("label"),source=p.get("source"),
                                           version=fingerprint(p.get("text"))) for p in request.get("parts",())]
            if delivery:
                request["documents"] = delivery
            if history is None or restored:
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
                request['tools'] = pi_tools(writable, with_diff, artifacts,options.get("disabled_tools", ()),checks,ocr=bool(ocr),knowledge=use_topics,scratch=access.scratch,journal=journal)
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
            if kind == "story_access" and payload.get("tool") == "read_artifact":
                ref = available.get(payload["name"])
                payload.update(attempt_id=self.item["id"], agent=reviewer or role, stage=stage,
                               source_attempt=Path(ref).parent.name if ref else None)
            # A log entry is independent of execution state and decision revisions.
            with tx(self.engine.store) as db:
                log_entry(db, kind, payload)

        if using_pi and journal:
            def query_journal(name, args):
                return journal_tools.handle(self, journal, name, args, stage=stage, agent=reviewer or role,
                                            emit=on_event, allowed=journal_tools.allowed_files(self,recipient))
            on_event.story_query = query_journal
            on_event.story_tools = journal
        if access.checks and not using_pi:
            self._check_event = on_event
            self._check_call = call_id
        if checks:
            def check(args):
                if reviewer or stage in ("incident_replay","verify_analysis","review_analysis"):
                    from .build_checks import reviewer_check
                    result = reviewer_check(self, args, emit=on_event)
                    metadata = {k:v for k,v in result.items() if k in ("purpose","project","exit_code","status")}
                    result = journal_tools.check_evidence(self, result, metadata, journal)
                    on_event("agent_message", {"tool":"run_check", "text":"Pi · run_check · " + result["status"], "check":metadata})
                    return result
                def snapshot():
                    return check_run_workspace(self.engine.store, self.task["id"], self.run_id,
                                               self.workspace, snapshot=True)
                before = snapshot()
                result = run_check(self, args, emit=on_event)
                metadata = {k:v for k,v in result.items() if k in ("purpose","project","exit_code","status")}
                if result.get("status") in ("passed", "failed"):
                    metadata.update(snapshot=before, files=result["files"])
                    after = snapshot()
                    if after != before:
                        metadata["after"] = after
                    # Keep redacted excerpts in the private evidence, never in the event stream.
                    records = self.data.setdefault("build_checks", [])
                    records.append(dict(metadata, output_tail=result["output"][-400:]))
                result = journal_tools.check_evidence(self, result, metadata, journal)
                label = " · ".join(str(metadata[k]) for k in ("purpose","project","status") if k in metadata)
                on_event("agent_message", {"tool":"run_check", "text":"Pi · run_check · " + label, "check":metadata})
                return result
            on_event.run_check = check
            on_event.checks = checks
        if using_pi and access.scratch:
            on_event.scratch = True
        if using_pi and ocr:
            if isinstance(ocr, ocr_tools.Investigation):
                ocr.disabled = options.get("disabled_tools", ())
            on_event.ocr = ocr
        if using_pi and use_topics:
            def read_knowledge(args):
                rule = knowledge.read(self,args)
                on_event("agent_message",knowledge.read_event(rule))
                return rule
            on_event.read_knowledge = read_knowledge
        if using_pi and not writable:
            on_event.register_cancel = lambda callback: self.engine.cancellations.update({self.run_id: callback})
        if streams_events:
            kwargs['on_event'] = on_event
            if options:
                kwargs['parameters'] = options
        try:
            if using_pi:
                # Only named outputs of this run and Story, never the internal run directory.
                kwargs['artifacts'] = {name: (self.safe_path(extra[name]).read_text(encoding="utf-8")
                                              if name in extra else self.read(name)) for name in artifacts}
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
            if isinstance(ocr, ocr_tools.Investigation):
                # Research can add references after the initial diagnosis. Later
                # readers must stay inside that same set when the worker restarts.
                self.state["ocr_refs"] = list(ocr.refs)
                self.data["ocr_limits"] = dict(refs=list(ocr.refs), calls=ocr.calls)
            if using_pi:
                self.engine.cancellations.pop(self.run_id, None)
        ok = result.get('status') == 'ok'
        unsafe_retry = using_pi and writable and not ok and result.get("write_started")
        stop_kind = (result.get("diagnostic") or {}).get("kind")
        exhausted = using_pi and not ok and stop_kind in ("length", "context")
        restart = (exhausted and not unsafe_retry and not restored and not continuation
                   and previous.get("session_id") and session_key and not self.item.get("browser_actions"))
        if unsafe_retry:
            result["error"] += " Началась запись файлов. Проверьте изменения перед новым запуском."
        if ok and writable:
            self.check_workspace(capture=True)
        with tx(self.engine.store) as db:
            message = public_message(result.get('text'))
            if ok and not streams_events and message:
                log_entry(db, 'agent_message', message)
            # Keep full responses with the private, explicitly requested context only.
            if sensitive:
                # Provider snapshots repeat the original document outside the masked prompt.
                for runtime in ("pi", "cli"):
                    if result.get(runtime):
                        request[runtime] = {k:v for k,v in result[runtime].items()
                                            if k in ("thinking", "usage", "context_window", "compactions")}
                if exhausted:
                    request.setdefault("pi", {})["diagnostics"] = [{"kind":stop_kind}]
                if using_pi and writable and result.get("deadline") in ("idle", "total"):
                    # The recovery inspector needs the timeout marker, never the provider payload.
                    request.setdefault("pi", {})["diagnostics"] = [{"kind":"timeout", "deadline":result["deadline"]}]
            elif using_pi and result.get("pi"):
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
                    batch = getattr(self, "intake_batch", None)
                    if batch and not continuation and any(p["label"] == "Дополнительные свидетельства"
                            and p["text"] == batch[0] for p in getattr(prompt, "parts", ())):
                        self.item.setdefault("intake_turns", {})[turn_key] = dict(
                            through=batch[1], call_id=call_id, agent=reviewer or role, stage=stage)
                if session_key:
                    receipt = session_documents.receipt(result, model, documents, prompt)
                    receipt["attempt_id"] = self.item["id"]
                    if sensitive:
                        receipt["ocr_history"] = True
                    if shared:
                        receipt["seen"] = {**previous.get("seen", {}), **enrich_layers(prompt)}
                    sessions[session_key] = receipt
            if not unsafe_retry:
                self.item.pop('pending_write', None)
            completed = {"call_id":call_id}
            if reviewer and ok:
                try:
                    from .text_formats import handoff
                    verdict = handoff(result["text"], "feedback")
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
            if restart:
                sessions.pop(session_key, None)
                log_entry(db, "agent_message", {"text":"Pi исчерпал контекст или прервал ответ. "
                          "Composer восстанавливает задание в новой сессии из артефактов."})
            record(db,self.run_id,self.state,'call_completed',completed)
        if restart:
            # The failed provider turn is in the ledger. Repeat only this call with
            # all original input layers. A fresh call cannot recursively retry itself.
            self.check_workspace()
            return self.dispatch(original_prompt, role, model, writable, reviewer, turn_key, recipient,
                                 continuation, stage, access=access, review_reader=review_reader, restored=True)
        if not ok:
            if exhausted and unsafe_retry:
                raise PiContextInterrupted(result["error"])
            if using_pi and result.get("deadline") in ("idle","total"):
                raise PiTimeout(result["error"])
            raise RuntimeError(result.get('error') or 'Codex failed')
        return result['text']
