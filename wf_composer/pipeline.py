"""Persisted, sequential workflow execution, with one active worker per run."""
import hashlib
import json
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from . import projects
from .story_order import ordered as flatten
from .attempts import current_outputs, decide_output
from . import build_routing, route_reasoning
from .codex import run_codex
from .engine_context import RunContext, Suspend
from .engine_storage import SCHEMA, dump, load_run, now, record, tx, uid
from .git_ops import WorkspaceChanged
from .model_context import Prompt, part
from .revision import OUTPUTS, prepare_revision, previous_output
from .test_recovery import offer, inspect_tests, inspect_build, resume_interrupted
from .pi_runner import PiTimeout, PiContextInterrupted
from . import findings as issues, review_findings, scope_review

class DecisionConflict(ValueError):
    pass

def item(phase, story=None, **extra):
    return {'id':uid(),'phase':phase,'story_id':story,**extra}

def cycle(phases, story):
    # A review without Build inspects the project once, outside the Story loop.
    per_story = ('test_first','build','verify','review') if 'build' in phases else ('test_first',)
    return [item(p,story) for p in phases if p in per_story]

def _return_steps(phases, story, start, source, feedback):
    # Reuse prior documents and intact tests. Always measure and review changed code afresh.
    return [item(phase, story, feedback="" if source == "verify" and phase in ("verify", "review") else feedback,
                 revise=phase not in ("verify", "review"),
                 recheck=phase == "verify",
                 **({"return_from": source} if phase == start else {}))
            for phase in phases[phases.index(start):] if phase != "approve"]



def _epic_index(tree):
    # Pin membership and labels to the run without adding metadata to model inputs.
    return [dict(id=node["id"], title=node.get("title", ""), description=node.get("description", ""),
                 story_ids=[story["id"] for story in node["stories"]])
            for node in tree if node.get("stories") and node.get("id")]


def _map_progress(state):
    queue = state.get("queue") or []
    current = queue[0] if queue else {}
    checks = current.get("data", {}).get("quality_checks", {}).values()
    failed_checks = sorted({c["purpose"] for c in checks if c.get("purpose") and c.get("exit_code") != 0})
    upcoming, returns = {}, {}
    for entry in queue:
        story_id = entry.get("story_id")
        if story_id is not None and story_id not in upcoming:
            upcoming[story_id] = entry["phase"]
            if entry.get("return_from"):
                returns[story_id] = entry["return_from"]
        for sid in entry.get("pending_stories", ()):
            upcoming.setdefault(sid, entry["phase"])
    return dict(epics=state.get("epics", []), hierarchical=state.get("hierarchical", bool(state.get("stories"))),
                upcoming=upcoming, pending=current.get("pending_stories", []),
                returns=returns, return_from=current.get("return_from"),
                stage=current.get("active_stage"), reviewer=current.get("active_reviewer"),
                check=current.get("active_check"), failed_checks=failed_checks, output="result" in current,
                knowledge_reads=len(state.get("knowledge_reads", ())),
                has_rules=any(state.get("knowledge", {}).get(k) for k in ("rules", "legacy")),
                task_text=state.get("task", {}).get("prompt", ""))


def output_prompt(ctx, reviewer, result_text, *, allow_scope=True, build_routes=()):
    from . import knowledge
    instruction = ('Assess this phase output as ' + reviewer + '. Return only JSON '
                   '{"verdict":"pass" or "reject","feedback":"...","findings":true or false}.')
    artifact = {"enrich": "context_pack.md", "architect": "architecture.md", "plan": "plan.md",
                "verify": "verify.json", "review": "review.json"}.get(ctx.phase)
    if ctx.phase == "verify":
        from .verify_routing import REVIEW_GUIDE
        instruction += " " + REVIEW_GUIDE
    instruction += " " + review_findings.GUIDE
    parts = [part("Задание ревьюеру", reviewer, instruction),
             part("Результат фазы", ctx.phase, result_text, "\n", artifact)]
    if build_routes:
        parts[1:1] = build_routing.instructions(build_routes)
    if ctx.phase == "enrich":
        from .causal_analysis import JUDGE
        parts.insert(-1, part("Проверка первопричины", "Enrich", JUDGE))
    if ctx.phase in ("architect", "plan"):
        parts.insert(-1, part("Граница решения", ctx.phase,
            "Сопоставь предложенный объём с исходным инцидентом. Если нужное различие теряется "
            "при передаче данных, проверен ли более простой способ сохранить его у источника? "
            "Отличи доказанное ограничение от непроверенной возможности."))
    if (allow_scope and ctx.phase in scope_review.DOCUMENTS and reviewer == "judge"
            and ctx.config["phases"]["enrich"]["settings"].get("scope_decider")):
        parts.insert(1, part("Спорные требования", ctx.phase, scope_review.ENRICH_SCOPE))
    if (reviewer == "judge" and ctx.phase == "enrich" and ctx.config["phases"]["enrich"]["settings"].get("use_kb")
            and (knowledge.current(ctx)["rules"] or knowledge.current(ctx).get("legacy"))):
        parts.insert(-1, part("Проверка оснований", "Судья",
            "Если единственное основание обязательного требования — текущее поведение кода или совет из базы, "
            "верни reject и попроси отделить наблюдаемое поведение от ожидаемого."))
    if reviewer == "judge" and ctx.phase in ("enrich", "architect", "plan", "test_first"):
        parts.insert(-1, part("Соразмерность", "Судья",
            "Проверь, соразмерны ли документ, Story или граф задаче и рискам. Выяви повтор ТЗ, плана, "
            "истории работы, дубли проверок и новые обязательства без основания. Укажи, что можно убрать "
            "без потери требований, решений, ограничений и проверок. Если повторы скрывают обязательный "
            "результат или расширяют объём, верни reject. Для безвредных повторов дай рекомендацию "
            "с findings=true без нового цикла. Не отклоняй за длину или необходимую детализацию."))
    if ctx.phase in ("test_first","build","verify","review") and getattr(ctx,"story",None):
        from .impact_scope import BOUNDARY
        parts.insert(-1, part("Охват Story", "Composer", BOUNDARY))
    if ctx.phase == "review":
        from .route_reasoning import JUDGE
        parts.insert(-1, part("Проверка решения", "Review",
                          "Проверь выводы и маршрут Review. Если возврат обоснован, подтверди его через pass. "
                          "Если выводы или маршрут требуют доработки, верни reject с причиной. " + JUDGE))
    if ctx.phase == "approve":
        parts.append(part("Рекомендация", "Approve",
                          "Give an advisory verdict on all stories with a reason in feedback for the human decision.", "\n"))
    if ctx.phase == "architect":
        parts.append(part(knowledge.LOOKUP_LABEL, "Composer", knowledge.lookup_instructions(ctx)))
    return Prompt(parts)


class Engine:
    def __init__(self,store,*,runner=None,browser=None):
        self.cancellations={}
        self.store = store
        self.runner = runner or run_codex
        self.browser = browser
        self.lock = threading.Lock()
        self._start_locks={}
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
              base_branch=None,init_git=False,allow_empty_commit=False,merge=False,brief_policy=None):
        # A concurrent HTTP request must observe the active run before it
        # can allocate a second worktree or change the task's Git binding.
        pid=projects.get_task(self.store,task_id)["project_id"]
        with self.lock:
            launch=self._start_locks.setdefault(pid,threading.Lock())
        with launch:
            return self._start(task_id,config,workspace=workspace,base_sha=base_sha,stories=stories,
                               commands=commands,base_branch=base_branch,init_git=init_git,
                               allow_empty_commit=allow_empty_commit,merge=merge,brief_policy=brief_policy)

    def _start(self,task_id,config,*,workspace,base_sha,stories,commands,
               base_branch,init_git,allow_empty_commit,merge,brief_policy):
        from .config import effective_phases, normalise_config
        from .settings import SettingsService
        from .git_ops import prepare_worktree
        limits=dict(rounds=3,questions=24)
        if brief_policy is not None:
            if not isinstance(brief_policy,dict):
                raise ValueError("Ожидались лимиты брифинга")
            for key, value in brief_policy.items():
                # Older open clients still submit these two obsolete budget fields.
                if key in ("seconds", "tokens"):
                    continue
                if key not in limits or type(value) is not int or not 1<=value<={"rounds":10,"questions":100}[key]:
                    raise ValueError("Недопустимый лимит брифинга")
                limits[key]=value
        cfg = normalise_config(config)
        phases = list(effective_phases(cfg))
        run_id = uid()
        task = projects.get_task(self.store, task_id)
        pinned = None
        policy,prior_fixes = {},[]
        accepted=None
        project = projects.get_project(self.store,task['project_id'])
        with closing(self.store.connect()) as db:
            if db.execute("SELECT 1 FROM runs WHERE task_id=? AND status IN ('waiting','running')",(task_id,)).fetchone():
                raise DecisionConflict('This task already has an active run')
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='factory_tasks'").fetchone():
                source = db.execute("SELECT fingerprint FROM factory_tasks WHERE task_id=?", (task_id,)).fetchone()
                if source:
                    from .factory_flow import free_slots, pinned_prompts
                    pid = task["project_id"]
                    settings = db.execute("SELECT options FROM factory_settings WHERE project_id=?", (pid,)).fetchone()
                    if settings and free_slots(db, pid, json.loads(settings[0])) <= 0:
                        raise ValueError("Все места фабрики заняты. Дождитесь завершения активной задачи.")
                    from . import factory_ledger as ledger
                    previous=db.execute("""SELECT json_extract(state_json,'$.delivery.commit') FROM runs
                        WHERE task_id=? AND status='stopped' AND json_extract(state_json,'$.delivery.commit') IS NOT NULL
                        ORDER BY created_at DESC LIMIT 1""",(task_id,)).fetchone()
                    if previous:
                        task["prompt"]+="\n\nЕсть сохранённый кандидат "+previous[0]+". База изменилась. Сначала проверь актуальность исправления в новой рабочей копии. Проведи проверки заново."
                    from .factory_flow import validate_map
                    policy = ledger.policy(db,task_id)
                    validate_map(policy,cfg)
                    pinned = pinned_prompts(db, task_id)
                    if policy.get("sequence"):
                        if source and db.execute("SELECT state FROM factory_tasks WHERE task_id=?",(task_id,)).fetchone()[0]=="cancelled":
                            raise ValueError("Задача снята с очереди")
                        ordering=db.execute("""SELECT f.task_id FROM factory_tasks f JOIN tasks t ON t.id=f.task_id
                            JOIN factory_index i ON i.task_id=f.task_id
                            WHERE f.project_id=? AND t.number<? AND i.status IN ('queued','failed','waiting','running')
                            ORDER BY t.number LIMIT 1""",(pid,task["number"])).fetchone()
                        if ordering:
                            raise ValueError("Сначала завершите предыдущую задачу "+ordering[0])
                        if "build" in phases and not cfg["completion"]["auto_commit"]:
                            raise ValueError("Для передачи изменений следующей задаче включите локальный коммит")
                    merge=bool(policy.get("integrate"))
                    if "build" in phases:
                        from .git_ops import repo_status
                        saved_branch=db.execute("SELECT branch FROM factory_tasks WHERE task_id=?",(task_id,)).fetchone()[0]
                        if saved_branch and policy.get("sequence") and base_branch and saved_branch!=base_branch:
                            raise ValueError("Последовательная обработка требует ветку "+saved_branch)
                        base_branch=saved_branch or base_branch or repo_status(project["path"])["branch"]
                        prior_fixes=ledger.history(db,pid,base_branch)
                        if policy.get("sequence") and prior_fixes:
                            accepted=prior_fixes[0]["sha"]
                    if source[0].startswith("followup:"):
                        from .factory_followups import attach_source
                        attach_source(db, task, source[0])
                        if task.get("ocr_run_id") and ("enrich" not in phases or not cfg["phases"]["enrich"]["settings"].get("ocr_agent")):
                            raise ValueError("Для связанной задачи нужен агент сбора данных OCR в Enrich")
                    elif cfg["phases"]["enrich"]["settings"].get("ocr_agent") and not source[0].startswith("ocr:"):
                        linked=db.execute("""SELECT evidence FROM factory_events WHERE task_id=? AND status='finding'
                            ORDER BY id LIMIT 1""",(task_id,)).fetchone()
                        if linked and linked[0]:
                            task["ocr_run_id"]=linked[0]
                if source and source[0].startswith("ocr:"):
                    if "enrich" not in phases or not cfg["phases"]["enrich"]["settings"].get("ocr_agent"):
                        raise ValueError("Для задачи из уведомления нужен агент сбора данных OCR в Enrich")
                    task["ocr_run_id"] = source[0][4:]
            if not policy:
                from .factory_followups import attach_project_source
                attach_project_source(db, task)
        from .check_safety import validate_args
        if commands is None:
            commands=projects.list_commands(self.store, task["project_id"])
        for command in commands:
            validate_args(command["argv"])
        if stories is None:
            with closing(self.store.connect()) as db:
                saved = db.execute("SELECT hierarchy_json FROM engine_hierarchy WHERE task_id=?",(task_id,)).fetchone()
            stories = json.loads(saved[0]) if saved else []
        hierarchy = stories
        stories = flatten(hierarchy)
        ids = [s.get('id') for s in stories]
        if any(not isinstance(i,str) or not i.strip() for i in ids) or len(set(ids)) != len(ids):
            raise ValueError('Story IDs must be unique non-empty strings')
        isolated_tests = False
        if "test_first" in phases and "build" not in phases:
            from .git_ops import repo_status
            isolated_tests = bool(not workspace and repo_status(project["path"])["head"])
            if not isolated_tests:
                with closing(self.store.connect()) as db:
                    if db.execute("""SELECT 1 FROM runs WHERE project_id=? AND workspace=?
                            AND status IN ('waiting','running')""",(task["project_id"],str(Path(project["path"]).resolve()))).fetchone():
                        raise ValueError("Корневая папка уже используется. Для параллельной записи подготовьте базовый коммит.")
        if 'build' in phases or isolated_tests:
            if allow_empty_commit:
                from .git_ops import initial_files,repo_status,GitDecisionRequired
                if not repo_status(project["path"])["head"] and any(initial_files(project)):
                    raise GitDecisionRequired("initial_files","Выберите исходные файлы первого коммита")
            binding = prepare_worktree(self.store,task_id,base_branch,init_git=init_git,
                allow_empty_commit=allow_empty_commit,run_id=run_id,accepted=accepted)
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
        project_review = 'review' in phases and 'build' not in phases
        if not stories and not waits_for_stories and (not project_review or 'test_first' in phases):
            stories = [{'id':task_id,'title':task['prompt'],'description':task['prompt']}]
        queue = [item(p) for p in phases if p in ('enrich','architect','plan')]
        queue += [entry for s in stories for entry in cycle(phases,s['id'])]
        if project_review:
            queue.append(item('review'))
        if 'approve' in phases:
            queue.append(item('approve'))
        queue.append(item('complete'))
        state = dict(status='running',task=task,project_root=project['path'],queue=queue,
            default_model=getattr(self.runner, 'default_model', None),
            stories=stories,epics=_epic_index(hierarchy),hierarchical=hierarchical,phases=phases,sessions={},results=[],artifacts={},
            prompts=pinned or SettingsService(self.store).prompt_snapshot(task['project_id'], include_defaults=True),
            commands=commands,
            counts={},clean={},signals=[],review_choice={},merge=merge,
            brief_policy=limits, scope_review=True)
        if policy:
            state.update(factory=policy,prior_fixes=[] if policy.get("isolated_history") else prior_fixes)
        if isolated_tests:
            state["isolated_tests"]=True
        if any(p in phases and cfg["phases"][p]["settings"]["use_kb"] for p in ("enrich","architect")):
            from .knowledge import snapshot
            state["knowledge"] = snapshot(project["path"], workspace)
        with tx(self.store) as db:
            try:
                db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(run_id,task_id,project['id'],
                    str(Path(workspace).resolve()),base_sha,None,None,'running',0,dump(cfg),dump(state),now(),now()))
            except sqlite3.IntegrityError as exc:
                raise DecisionConflict('Task already running') from exc
            if policy:
                from .factory_journal import manifest, SOURCE
                if not policy.get("isolated_history"):
                    state["incident_refs"]=[row[0] for row in db.execute(
                        SOURCE+" SELECT DISTINCT incident FROM linked WHERE task_id=?2",(project["id"],task_id))]
                db.execute("INSERT INTO journal_manifests VALUES(?,?)",(run_id,dump(manifest(state,cfg))))
            record(db,run_id,state,'started',{'phases':phases})
        self._safe_launch(run_id)
        return run_id

    def state(self,run_id):
        with closing(self.store.connect()) as db:
            return self._state(db, run_id)

    @staticmethod
    def _state(db, run_id):
        row,s = load_run(db,run_id)
        request = db.execute("SELECT action FROM run_requests WHERE run_id=?", (run_id,)).fetchone()
        binding = db.execute("SELECT branch FROM task_worktrees WHERE run_id=? AND task_id=?",
                             (run_id, row['task_id'])).fetchone()
        result = {k:row[k] for k in row.keys() if k not in ('state_json','config_json')}
        if row["status"]=="running":
            active = db.execute("SELECT call_id,started_at FROM calls WHERE run_id=? AND status='running' ORDER BY rowid DESC LIMIT 1",(run_id,)).fetchone()
            if active:
                last = db.execute("""SELECT created_at,kind,
                    CASE WHEN kind='agent_message' THEN json_extract(payload,'$.active_tool') END
                    FROM events WHERE run_id=? ORDER BY id DESC LIMIT 1""",(run_id,)).fetchone()
                result["activity"] = dict(start=active[1], last=last[0], kind=last[1], **s["queue"][0].get("activity",{}))
                if last[2]:
                    result["activity"]["active_tool"] = last[2]
        if s.get('brief_policy') and s.get('queue') and s['queue'][0]['phase']=='enrich':
            questions = s['queue'][0].get('data',{}).get('interview',[])
            policy = {k:v for k,v in s["brief_policy"].items() if k in ("questions","rounds")}
            result['brief_progress'] = dict(policy, total=len(questions), done=sum('answer' in q for q in questions))
        if s.get("factory"):
            result.update(factory=s["factory"],routing=s.get("routing"),prior_fixes=s.get("prior_fixes",[]),snapshot=s.get("snapshot"))
        result.update(findings=s.get("findings", []), pending_control=request[0] if request else None, git_branch=binding[0] if binding else None,
                      worktree_count=int(bool(binding) and row['status'] in ('running','waiting')),
                      map_progress=_map_progress(s),
                      decision=offer(s, db), stories=s['stories'], config=json.loads(row['config_json']),
                      artifacts=[{'story_id':sid or None,'name':k,'path':v,
                                  **({'version':s.get('map_versions',{}).get(sid)} if k=='test_paths.md' else {})}
                                 for sid,a in s['artifacts'].items()
                                 for k,v in a.items()] + s.get('prior_route_files',[]),delivery=s.get('delivery'))
        # A defect consumes the Story's shared Build allowance. Rejection at the
        # output gate consumes a separate retry on this particular phase attempt.
        if s.get('queue') and row['status'] in ('running', 'waiting'):
            step = s['queue'][0]
            editing = (result.get('decision') or {}).get('kind') == 'context_edit'
            if ('result' not in step or editing) and previous_output(s, step):
                result['revision_target'] = OUTPUTS[step['phase']][0]
                if not step.get('revision_of') or not result['map_progress'].get('stage'):
                    result['map_progress'].update(stage='revision',reviewer=None)
            if step.get('story_id') is not None:
                result['corrections_left'] = s.get('counts', {}).get(step['story_id'])
            if step.get('phase') == 'review':
                result['review_retries_left'] = step.get('retries')
        return result

    def request_control(self, run_id, action):
        if action == 'interrupt_read':
            cancel = self.cancellations.get(run_id)
            if not cancel:
                raise DecisionConflict('Вызов уже завершён или выполняется запись.')
            cancel()
            return self.state(run_id)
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

    def map_events(self, run_id, after=0):
        """Timeline markers use phase transitions and call metadata, never request bodies."""
        with closing(self.store.connect()) as db:
            if not db.execute("SELECT 1 FROM runs WHERE run_id=?", (run_id,)).fetchone():
                raise KeyError(run_id)
            rows = db.execute("""
                SELECT e.id, e.phase, e.story_id, e.kind,
                    CASE
                        WHEN e.kind='transition' THEN json_object('return_from',json_extract(e.payload,'$.return_from'))
                        WHEN e.kind IN ('build_route','verify_route','review_route') THEN json_object(
                            'route',json_extract(e.payload,'$.route'),
                            'actor',json_extract(e.payload,'$.actor'),
                            'review_enabled',json_extract(e.payload,'$.review_enabled'),
                            'reason',substr(json_extract(e.payload,'$.reason'),1,480))
                        WHEN e.kind='waiting' THEN json_object('kind',json_extract(e.payload,'$.kind'))
                        WHEN e.kind='decision' THEN json_object(
                            'action',json_extract(e.payload,'$.action'),
                            'args',json_object(
                                'story_ids',json_extract(e.payload,'$.args.story_ids'),
                                'return_phases',json_extract(e.payload,'$.args.return_phases'),
                                'feedback',CASE WHEN json_extract(e.payload,'$.action')='rework'
                                    THEN substr(json_extract(e.payload,'$.args.feedback'),1,480) END,
                                'phase',json_extract(e.payload,'$.args.phase'),
                                'retry_measurement',json_extract(e.payload,'$.args.retry_measurement')))
                        WHEN e.kind='call_started' THEN json_object(
                            'stage',coalesce(json_extract(e.payload,'$.request.stage'),
                                CASE WHEN json_extract(e.payload,'$.request.recipient') LIKE 'gate:%'
                                    THEN 'gate' ELSE e.phase END),
                            'agent',coalesce(json_extract(e.payload,'$.reviewer'),c.agent))
                    END AS detail
                FROM events e LEFT JOIN calls c ON e.kind='call_started'
                    AND c.call_id=json_extract(e.payload,'$.call_id') AND c.run_id=e.run_id
                WHERE e.run_id=? AND e.id>? AND e.kind IN
                    ('phase_started','phase_completed','phase_rejected','transition','waiting',
                     'build_route','verify_route','review_route',
                     'decision','phase_output','call_started','call_completed','review_deferred')
                ORDER BY e.id LIMIT 1000""", (run_id, int(after)))
            events = []
            for row in rows:
                event = {k: row[k] for k in ('id', 'phase', 'story_id', 'kind')}
                if row['detail']:
                    event['call' if row['kind'] == 'call_started' else 'payload'] = json.loads(row['detail'])
                events.append(event)
            return events

    def events(self,run_id,after=0):
        with closing(self.store.connect()) as db:
            if not db.execute("SELECT 1 FROM runs WHERE run_id=?", (run_id,)).fetchone():
                raise KeyError(run_id)
            # The live feed never transports full requests or session paths. Join on
            # both keys so old runs can be traced without a schema migration.
            rows = db.execute("""
                SELECT json_extract(e.payload,'$.request.summary_ids') AS summary_ids, e.id, e.run_id, e.task_id, e.story_id, e.phase, e.kind, e.created_at,
                       CASE WHEN e.kind='call_started' THEN json_remove(e.payload,'$.request')
                            WHEN e.kind='story_note' THEN json_remove(e.payload,'$.text','$.title')
                            ELSE e.payload END AS payload,
                       json_extract(e.payload,'$.request.stage') AS stage,
                       json_extract(e.payload,'$.request.recipient') AS recipient,
                       json_extract(e.payload,'$.request.runtime') AS runtime,
                       json_extract(e.payload,'$.request.resumed') AS resumed,
                       c.call_id, c.session_id, c.model, c.agent, c.status, c.attempt_id,
                       c.started_at, c.finished_at, c.input_tokens, c.output_tokens, c.cached_input_tokens
                FROM events e LEFT JOIN calls c ON e.kind IN ('call_started','call_completed')
                    AND c.call_id=json_extract(e.payload,'$.call_id') AND c.run_id=e.run_id
                WHERE e.run_id=? AND e.id>? ORDER BY e.id LIMIT 1000""", (run_id,int(after)))
            events = []
            for row in rows:
                event = {k:row[k] for k in ('id','run_id','task_id','story_id','phase','kind','created_at')}
                event['payload'] = json.loads(row['payload'])
                if row['call_id']:
                    call = {k:row[k] for k in ('model','agent','status','attempt_id','started_at','finished_at',
                                               'input_tokens','output_tokens','cached_input_tokens')}
                    if row['session_id']:
                        identity = dump([run_id, row['session_id']])
                        call['session'] = hashlib.sha256(identity.encode()).hexdigest()[:16]
                    if row['kind'] == 'call_started':
                        recipient = row['recipient'] or ''
                        if row['summary_ids']:
                            call['summary_ids'] = json.loads(row['summary_ids'])
                        call['stage'] = row['stage'] or ('gate' if recipient.startswith('gate:') else row['phase'])
                        call['runtime'] = row['runtime'] or ('pi' if (row['model'] or '').startswith('pi/') else 'cli')
                        call['resumed'] = bool(row['resumed'])
                    event['call'] = call
                events.append(event)
            return events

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

    @staticmethod
    def _proposal_options(step, current, *, changed=False):
        """A board draft belongs to the editor. Only a draft created by this attempt can be discarded."""
        generated = step.setdefault('generated_proposal', step['proposal'])
        draft = current['draft']
        tree = draft if draft is not None else current['accepted'] or generated
        step.update(proposal=tree, hierarchy_revision=current['revision'])
        actions = ['accept', 'edit_accept', 'skip']
        details = {'epics': tree, 'text': dump(tree), 'hierarchy_revision': current['revision']}
        if changed:
            details['feedback'] = 'Иерархия изменилась. Проверьте актуальную версию и подтвердите решение заново.'
        if tree != generated:
            actions.append('accept_generated')
            details['generated'] = generated
            details.setdefault('feedback', 'Показана ваша версия. Предложение Plan доступно отдельно.')
        if step.get("hierarchy_advice"):
            details["feedback"] = (details.get("feedback", "") + "\nСудья по Story · " +
                                   step["hierarchy_advice"]).strip()
        return actions, details

    def save_proposal(self, run_id, body):
        """Save a pending proposal without accepting a plan or launching any worker."""
        with tx(self.store) as db:
            row, state = load_run(db, run_id)
            d = state.get("decision") or {}
            if (row["status"] != "waiting" or d.get("kind") != "hierarchy" or
                    d["decision_id"] != body.get("decision_id") or d["revision"] != body.get("revision")):
                raise DecisionConflict("Предложение изменилось. Обновите страницу.")
            step = state["queue"][0]
            current = self.hierarchy.update_in_transaction(
                db, row["task_id"], "draft", body["epics"], step["hierarchy_revision"])
            step["owns_draft"] = False
            actions, details = self._proposal_options(step, current)
            self._pause(db, row, state, state["answer_key"], "hierarchy", d["prompt"], actions, details)
            return self._state(db, run_id)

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
            d = offer(s, db)
            if not d or d['decision_id'] != decision_id or d['revision'] != revision:
                raise DecisionConflict('Stale decision')
            if action not in d['actions']:
                raise ValueError('Unavailable decision action')
            if action!="stop" and s.get("factory",{}).get("release_waiting"):
                opts=json.loads(db.execute("SELECT options FROM factory_settings WHERE project_id=?",(row["project_id"],)).fetchone()[0])
                count=db.execute("SELECT COUNT(*) FROM runs WHERE project_id=? AND status='running'",(row["project_id"],)).fetchone()[0]
                if count>=opts["parallel"]:
                    raise DecisionConflict("Все места заняты. Повторите решение после освобождения места.")
            step = s['queue'][0]
            if action in ("replace_measurement", "compare_mutations"):
                from .measurement_recovery import replace
                replace(RunContext(self, row, s), d, action, args)
            if action in ("inspect_tests","complete_tests","inspect_build","complete_build"):
                build = action.endswith("_build")
                stage = "build_recovery" if build else "test_recovery"
                plan = (inspect_build if build else inspect_tests)(RunContext(self, row, s), db)
                if action.startswith("inspect_"):
                    db.execute('UPDATE engine_decisions SET action=?,args=? WHERE decision_id=?',
                               (action,dump(args),decision_id))
                    self._pause(db,row,s,'recovery',stage,
                                'Проверьте файлы Build перед продолжением.' if build else
                                'Проверьте состав частично записанных тестов. Существующие функции сохранятся.',
                                ['complete_build' if build else 'complete_tests',action,'stop'],plan)
                    return self._state(db,run_id)
                if d['kind'] != stage or plan != d['details']:
                    raise DecisionConflict('Состав файлов изменился. Повторите проверку.')
                if build:
                    note = args.get("note", "")
                    if not isinstance(note, str) or len(note)>4000:
                        raise ValueError("Ожидался комментарий до 4000 символов.")
                    plan["note"] = note.strip()
                step[stage] = plan
                step.pop('pending_write')
            if d['kind'] == 'hierarchy':
                current = self.hierarchy._read(db, row['task_id'])
                if current['revision'] != step['hierarchy_revision']:
                    step['owns_draft'] = False
                    actions, details = self._proposal_options(step, current, changed=True)
                    if action == 'edit_accept' and isinstance(args.get('text'), str):
                        details['previous_edit'] = args['text']
                    self._pause(db, row, s, s['answer_key'], 'hierarchy', d['prompt'], actions, details)
                    return self._state(db, run_id)
            _validate(d,action,args)
            db.execute('UPDATE engine_decisions SET action=?,args=? WHERE decision_id=?',(action,dump(args),decision_id))
            key = s.pop('answer_key')
            s.pop('decision')
            if action == "review_route":
                from .factory_route import reopen
                reopen(s,d)
            elif action == "recheck_ocr":
                from .ocr_gate import recheck
                recheck(step)
                s["status"] = "running"
            elif key == 'manual_pause':
                if "review_evidence" in args:
                    note = args["review_evidence"]
                    tree = (s.get("snapshot") or {}).get("tree")
                    if (step['phase'] != 'build' or step.get("pending_write") or not tree
                            or args.get("tree") != tree or not isinstance(note, str)
                            or not note.strip() or len(note)>4000):
                        raise ValueError("Ожидался отчёт для текущего снимка Build до 4000 символов.")
                    step["review_evidence"] = {"tree":tree, "observations":note.strip()}
                if "verify_scope" in args:
                    from .verify_scope import prepare_verification
                    queue = s["queue"]
                    if step["phase"] == "build":
                        if step.get("pending_write") or len(queue)<2 or queue[1]["story_id"] != step["story_id"]:
                            raise ValueError("No matching Verify after Build.")
                        queue = queue[1:]
                    if queue[0]["phase"] != "verify" or queue[0].get("entered"):
                        raise ValueError("Verify has already started or is not next.")
                    prepare_verification(RunContext(self, row, dict(s, queue=queue)), args)
                elif "retry_measurement" in args:
                    from .verify_scope import retry_measurement
                    retry_measurement(RunContext(self, row, s), args["retry_measurement"])
                s['status'] = 'running'
            elif key == 'recovery':
                if action == 'stop':
                    s['status']='failed'
                else:
                    s['status']='running'
                    if d['kind'] == 'workspace_changed':
                        self._repeat_checks(s)
                    if 'verify_scope' in args:
                        if d['kind'] != 'operation_failed' or action != 'retry':
                            raise ValueError('Expected retry of a failed Verify check.')
                        from .verify_scope import select
                        step['verify_scope'] = select(RunContext(self, row, s), args['verify_scope'])
                    if d['kind'] == 'operation_failed' and step['phase'] == 'build' and action == 'retry':
                        from .verify_routing import restorable, restore
                        if restorable(s) and "retry_measurement" not in args:
                            restore(RunContext(self, row, s))
                            step = s["queue"][0]
                            record(db, run_id, s, "verify_restored", {
                                "text":"Verify анализирует ранее сохранённые результаты на той же версии файлов.",
                                "revision_of":step["revision_of"]})
                        elif "retry_measurement" in args:
                            from .verify_scope import retry_measurement
                            retry_measurement(RunContext(self, row, s), args["retry_measurement"])
                        note = args.get("note", "")
                        if not isinstance(note, str) or len(note) > 4000:
                            raise ValueError("Ожидался комментарий до 4000 символов.")
                        if step["phase"] == "verify":
                            step["feedback"] = note.strip()
                        else:
                            step["build_retry_note"] = note.strip()
                    if 'local_checks' in args:
                        from .verify_scope import local_check
                        checks = args['local_checks']
                        if (action != 'retry' or d['kind'] != 'operation_failed' or step['phase'] != 'verify'
                                or not isinstance(checks, dict) or step.get('active_check') not in checks):
                            raise ValueError('Expected retry of a local measurement.')
                        ctx = RunContext(self, row, s)
                        for purpose, digest in checks.items():
                            local_check(ctx, purpose, digest)
                        step['local_checks'] = checks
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
                        raise ValueError('Требуется список Epic.')
                    if type(args.get('hierarchy_revision')) is not int:
                        raise ValueError('Требуется версия иерархии.')
                    changed = self.hierarchy.update_in_transaction(db, row['task_id'], 'accept',
                                                                 args['epics'], args['hierarchy_revision'])
                    if not flatten(changed['accepted']):
                        raise ValueError('Добавьте хотя бы одну Story для продолжения Plan.')
                    step['resolved_hierarchy'] = changed['accepted']
                elif d['kind']=='hierarchy':
                    if action == 'skip':
                        if step.get('owns_draft', True):
                            self.hierarchy.update_in_transaction(db, row['task_id'], 'discard', None,
                                                                 step['hierarchy_revision'])
                        step['resolved_hierarchy'] = []
                    else:
                        tree = json.loads(args['text']) if action=='edit_accept' else step['proposal']
                        if action == 'accept_generated':
                            tree = step['generated_proposal']
                        changed = self.hierarchy.update_in_transaction(db, row['task_id'], 'accept', tree,
                                                                      step['hierarchy_revision'])
                        step['resolved_hierarchy'] = changed['accepted']
                        if step.get("hierarchy_advice") and tree == step.get("generated_proposal"):
                            for entry in s["results"]:
                                if entry["attempt_id"] == step["id"]:
                                    entry["hierarchy_advice"] = step["hierarchy_advice"]
                if d["kind"] == "approve":
                    step["approval_recommendations"] = d["details"].get("recommendations", [])
                step.setdefault('answers',{})[key]={'action':action,'args':args}
                if d['kind'].startswith('register_') and action=='reject':
                    step['rejected_registration'] = key
                s['status']='running'
            record(db,run_id,s,'decision',{'decision_id':decision_id,'action':action,'args':args})
        if s['status']=='running':
            self._safe_launch(run_id)
        elif s['status']=='failed' and self.browser:
            for story in s['stories']:
                self.browser.close_story(run_id, story['id'])
        return self.state(run_id)

    def _safe_launch(self,run_id):
        try:
            self._launch(run_id)
        except Exception as exc:
            self.lost_worker(run_id,type(exc).__name__)

    def lost_worker(self,run_id,reason=""):
        with tx(self.store) as db:
            row,state=load_run(db,run_id)
            if state["status"]!="running":
                return
            pending=state["queue"][0].get("pending_write")
            self._pause(db,row,state,"recovery","interrupted","Исполнитель не запущен или прервался. "+reason,
                        ["stop"] if pending else ["retry","stop"],{"pending_write":pending})
            db.execute("UPDATE calls SET status='interrupted',finished_at=? WHERE run_id=? AND status='running'",
                       (now(),run_id))

    def recover_reads(self):
        # Only unentered, read-only steps with no in-flight model or filesystem operation.
        with closing(self.store.connect()) as db:
            rows=db.execute("""SELECT run_id,state_json FROM runs WHERE status='waiting'
                AND phase IN ('enrich','plan','architect','review') AND NOT EXISTS
                (SELECT 1 FROM calls WHERE calls.run_id=runs.run_id AND status='interrupted')""").fetchall()
        for rid,raw in rows:
            state=json.loads(raw)
            step=state["queue"][0]
            d=state.get("decision",{})
            if (state.get("factory",{}).get("recover_reads") and d.get("kind")=="interrupted"
                    and "retry" in d["actions"] and not step.get("pending_write")
                    and not step.get("answers") and not step.get("proposal")
                    and not step.get("result") and not step.get("calls")):
                try:
                    self.decide(rid,d["decision_id"],d["revision"],"retry")
                except ValueError:
                    continue

    def _launch(self,run_id):
        threading.Thread(target=self._drive,args=(run_id,),daemon=True,name='wf-'+run_id[:8]).start()

    def before_operation(self, ctx):
        # A long briefing can contain dozens of calls. Honor controls at a safe
        # boundary; completed calls/checks are already cached on the same step.
        with tx(self.store) as db:
            request = db.execute("DELETE FROM run_requests WHERE run_id=? RETURNING action", (ctx.run_id,)).fetchone()
            if not request:
                return
            row, _ = load_run(db, ctx.run_id)
            if request[0] == "stop":
                self._stop(db, ctx.run_id, ctx.state)
            else:
                self._pause(db, row, ctx.state, "manual_pause", "manual_pause",
                            "Пауза перед следующей операцией. Результаты сохранены.", ["resume"], {})
        if ctx.state["status"] == "stopped":
            self._close_browsers(ctx.run_id, ctx.state)
        raise Suspend()

    def _drive(self,run_id):
        # Shared only by the readers of this run. Pause, stop and exit release it.
        ocr_cache = {}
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
            ctx.ocr_cache = ocr_cache
            try:
                ctx.check_phase_workspace()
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
                    retry = any(n.get("revision_of") == ctx.item["id"] for n in next_steps)
                    event = 'phase_rejected' if retry or ctx.item.get('result',{}).get('defect') and 'build' in state['phases'] else 'phase_completed'
                    if ctx.phase == "build" and next_steps and ctx.item.get("transition_event") == "phase_rejected" and ctx.item.get("build_choice"):
                        record(db, run_id, state, "build_route", dict(ctx.item["build_choice"],
                               story_id=ctx.sid, attempt_id=ctx.item["id"]))
                    record(db,run_id,state,ctx.item.get('transition_event',event),{'attempt_id':ctx.item['id']})
                    state['queue'][:1]=next_steps
                    if not state['queue']:
                        state['status']='done'
                        if state.get("factory"):
                            from .factory_ledger import save_fix
                            save_fix(db,run_id,state)
                        db.execute("DELETE FROM run_requests WHERE run_id=?", (run_id,))
                    record(db,run_id,state,'transition' if state['queue'] else 'done')
                if not state['queue']:
                    return
            except Suspend:
                return
            except WorkspaceChanged as exc:
                can_repeat = (ctx.phase in ('verify','review','approve','complete')
                              and any(r['phase'] == 'build' for r in state['results'])
                              and any(p in state['phases'] for p in ('verify','review')))
                prompt = ('Повторите проверки для текущих файлов или остановите запуск.' if can_repeat else
                          'Восстановите прежние файлы перед повтором или начните новый запуск.')
                self._wait(ctx, 'recovery', 'workspace_changed' if can_repeat else 'operation_failed',
                           f'{exc} {prompt}', ['retry', 'stop'], {'snapshot': state.get('snapshot')})
                return
            except Exception as exc:
                if getattr(exc,"code",None)=="base_changed" and state.get("factory"):
                    self._wait(ctx,"recovery","base_changed",str(exc),["retry","stop"],
                               {"commit":state.get("delivery",{}).get("commit")})
                    return
                if isinstance(exc, (PiTimeout, PiContextInterrupted)):
                    reason = "timeout" if isinstance(exc, PiTimeout) else "context"
                    try:
                        with tx(self.store) as db:
                            saved, persisted = load_run(db,run_id)
                            recovery = RunContext(self,saved,persisted)
                            if resume_interrupted(recovery, db, reason):
                                record(db,run_id,persisted,reason + "_resumed",{
                                    "stage":recovery.item.get("active_stage"),
                                    "attempt":recovery.item[reason + "_resumes"], "error":str(exc)})
                                continue
                    except Exception as inspection:
                        exc = RuntimeError(f"{exc} {inspection}")
                if isinstance(exc, sqlite3.Error):
                    # An aborted transaction may have modified the in-memory snapshot.
                    with closing(self.store.connect()) as db:
                        row, saved = load_run(db, run_id)
                    ctx = RunContext(self, row, saved)
                self._wait(ctx,'recovery','operation_failed',str(exc) or type(exc).__name__,
                           ['stop'] if ctx.item.get('pending_write') else ['retry','stop'],
                           {'phase':ctx.phase,'story_id':ctx.sid})
                return


    @staticmethod
    def _repeat_checks(state):
        """Invalidate the old decisions and check every implemented story against the new tree."""
        built = list(dict.fromkeys(r['story_id'] for r in state['results'] if r['phase'] == 'build'))
        phases = state['phases']
        queue = state['queue']
        # A later story may still need Test-First and Build. Preserve its entire cycle.
        boundary = next((i for i, step in enumerate(queue)
                         if step['phase'] in ('test_first', 'build')), len(queue))
        tail = queue[boundary:] if boundary < len(queue) else [
            item(p) for p in ('approve', 'complete') if p == 'complete' or p in phases]
        checks = [item(p, sid, recheck=True) for sid in built for p in ('verify','review') if p in phases]
        checks[0]['capture_changes'] = True
        state['queue'] = checks + tail
        state['clean'].clear()
        state['review_choice'].clear()
        state['rework'] = True
        state.pop('commit_message', None)
        state.pop('verified_snapshot', None)
        state['results'] = [r for r in state['results'] if r['phase'] not in ('verify','review')]
        for sid in built:
            for name in ('verify.json','verify-decision.json','branch-report.json','review.json'):
                state['artifacts'].get(sid, {}).pop(name, None)

    def _step(self,ctx):
        from .phase_content import execute_content, propose_hierarchy, parse_hierarchy
        from .phase_quality import execute_quality
        from .phase_delivery import finish
        p,s,step=ctx.phase,ctx.state,ctx.item
        if p=='review':
            routed=self._route_review(ctx)
            if routed is not None:
                return routed
        if p in ("test_first","build","verify") and "result" not in step:
            from .check_safety import preflight
            preflight(ctx)
        if ctx.story and ctx.story.get("requires_approval") and p in ("test_first","build"):
            approved = s.setdefault("approved_stories", [])
            if ctx.sid not in approved:
                response = ctx.ask("story_approval", f"Начать работу над {ctx.sid}? Внешние действия требуют отдельного разрешения.",
                        ["accept"], {"text": ctx.story["description"]})
                s.setdefault("story_decisions",{})[ctx.sid] = dict(
                    at=now(),note=str(response["args"].get("note","")).strip())
                approved.append(ctx.sid)
                ctx.checkpoint()
        if 'result' not in step:
            prepare_revision(ctx)
        if not step.get('entered'):
            step['entered']=True
            ctx.checkpoint('phase_started',{'attempt_id':step['id'],'feedback':step.get('feedback',''),
                                            'revision_of':step.get('revision_of')})
        if p=='complete':
            if s.get("factory") and not s.get("delivery"):
                from .factory_context import confirm_late_evidence
                confirm_late_evidence(ctx)
            finish(ctx)
            return []
        if p=='approve':
            return self._approve(ctx)
        if 'result' not in step:
            if p in ('enrich','architect','plan'):
                result={'text':execute_content(ctx,p)}
            else:
                result=execute_quality(ctx,{'test_first':'Test-First','build':'Build','verify':'Verify','review':'Review'}[p],
                                       prepare_environment=p in ('test_first','build','verify')) or {}
            if p == 'verify':
                from .verify_routing import analyze
                result = analyze(ctx, result)
            if p == 'review' and 'build' in s['phases']:
                from .review_routing import analyze
                result = analyze(ctx, result)
            step['result']=result
            s['results'].append(dict(phase=p,story_id=ctx.sid,result=result,attempt_id=step['id'],
                                     snapshot=s.get('snapshot'), outcome='pending'))
            for key,trigger in [('core_changed','ddd_core'),('contract_changed','contract'),
                                ('scanner_signals','security'),('confirmed_security','security')]:
                if result.get(key) and trigger not in s['signals']:
                    s['signals'].append(trigger)
            ctx.checkpoint('phase_output',{'attempt_id':step['id']})
        result=step['result']
        if p == "enrich" and ctx.sid is None and s.get("no_defect"):
            if s.get("factory"):
                from .factory_context import confirm_late_evidence
                confirm_late_evidence(ctx)
            from .phase_delivery import report
            decide_output(ctx,"accepted","Дефект не подтверждён")
            s["delivery"]=dict(status="no_defect",commit=None,merged=False)
            report(ctx)
            s["queue"][1:]=[]
            return []
        if p in ("verify", "review") and "build" in s["phases"] and "decision" not in result:
            # Upgrade a previously paused phase using its recorded evidence. An old
            # gate answer cannot approve a route which did not yet exist.
            from . import review_routing, verify_routing
            routing = verify_routing if p == "verify" else review_routing
            result = step["result"] = routing.analyze(ctx, result)
            for entry in s["results"]:
                if entry["attempt_id"] == step["id"]:
                    entry["result"] = result
            step.pop("gate_accepted", None)
            ctx.checkpoint("phase_output", {"attempt_id":step["id"]})
        if not step.get('gate_accepted'):
            issues.revised(ctx, "gate")
            feedback=self._gate(ctx,result)
            if feedback is not None:
                retry=self._rejected(ctx,feedback)
                if retry is not None:
                    if p == "build" and step.get("build_choice"):
                        build_routing.applied(ctx, retry)
                    decide_output(ctx, 'rejected', feedback)
                    return retry
            if p in ("verify", "review") and result.get("defect") and "build" in s["phases"]:
                decide_output(ctx, "rejected", result["decision"]["reason"])
                issues.quality_failure(ctx, result)
            else:
                decide_output(ctx, 'accepted', feedback or '')
                if not result.get("defect"):
                    issues.quality_pass(ctx, result)
            step['gate_accepted']=True
        if p == 'enrich' and ctx.sid is None:
            from . import factory_route
            if factory_route.enabled(s):
                factory_route.choose(ctx)
        if p in ("verify", "review") and "build" in s["phases"]:
            steps = self._apply_quality(ctx, result)
            if steps is not None:
                return steps
        if p=='plan' and not ctx.sid and not s['hierarchical']:
            settings = ctx.config['phases']['plan']['settings']
            if settings.get('decomposition_mode') == 'manual':
                ctx.ask('manual_hierarchy', 'Введите Epic и Story, затем утвердите иерархию.', ['accept'])
            elif settings['auto_slice'] and 'resolved_hierarchy' not in step:
                if 'proposal' not in step:
                    revision=step.setdefault("proposal_base", self.hierarchy.get(ctx.task['id'])['revision'])
                    proposal=propose_hierarchy(ctx)
                    proposal=scope_review.review_draft(ctx, proposal, stage="scope_hierarchy", parse=parse_hierarchy)
                    with tx(self.store) as db:
                        current = self.hierarchy._read(db, ctx.task['id'])
                        changed = current['revision'] != revision
                        step.update(proposal=proposal, owns_draft=not changed and current['draft'] is None)
                        if step['owns_draft']:
                            current = self.hierarchy.update_in_transaction(db,ctx.task['id'],'draft',proposal,revision)
                        actions, details = self._proposal_options(step, current, changed=changed)
                        record(db,ctx.run_id,s,'hierarchy_proposed')
                else:
                    current = self.hierarchy.get(ctx.task['id'])
                    changed = current['revision'] != step['hierarchy_revision']
                    if changed:
                        step['owns_draft'] = False
                    actions, details = self._proposal_options(step, current, changed=changed)
                if (s.get("factory",{}).get("auto_slice") and not changed and step.get("owns_draft")
                        and not step.get("hierarchy_advice") and not any(i.get("requires_approval") for i in flatten(step["proposal"]))):
                    with tx(self.store) as db:
                        accepted=self.hierarchy.update_in_transaction(db,ctx.task["id"],"accept",step["proposal"],step["hierarchy_revision"])
                        step["resolved_hierarchy"]=accepted["accepted"]
                        record(db,ctx.run_id,s,"hierarchy_accepted_auto")
                else:
                    ctx.ask('hierarchy','Accept the proposed stories or edit the proposal.', actions, details)
            stories = flatten(step.get('resolved_hierarchy', []))
            if stories:
                s['stories']=stories
                s['epics']=_epic_index(step['resolved_hierarchy'])
                s['hierarchical']=True
                s['queue'][1:]=[x for x in s['queue'][1:] if x['story_id'] is None]
                return [x for story in s['stories'] for x in cycle(s['phases'],story['id'])]
        if p=='review' and not result.get('defect'):
            key=ctx.sid or ''
            n=s['clean'].get(key,0)+1
            from .phase_quality import review_rounds
            required = review_rounds(ctx, result)
            settings = ctx.config["phases"][p]["settings"]
            if settings.get("adaptive_rounds") and n == 1:
                ctx.checkpoint("review_policy", {"text":f"Чистых раундов требуется · {required}" +
                               (" · небольшая проверенная правка" if required < settings["clean_runs_required"]
                                else " · по настройкам"), "required":required})
            s['clean'][key]=n
            if n < required:
                return [item('review',ctx.sid)]
        return []

    def _apply_quality(self, ctx, result):
        from .verify_routing import accepted
        s, sid, source = ctx.state, ctx.sid, ctx.phase
        route, feedback = result["decision"]["route"], result["decision"]["reason"]
        ctx.check_workspace()
        accepted(ctx, result)
        if source == "verify" and route == "review":
            s["verified_snapshot"] = s["snapshot"]
            return []
        if source == "review" and route == "approve":
            return None  # Continue through the configured clean rounds.
        if not (source == "review" and route == "human"):
            s.pop("verified_snapshot", None)
        s["clean"][sid] = 0
        if route in ("enrich", "architect", "plan", "build"):
            return self._correction(ctx, feedback, start=route)
        # Keep the existing tail and subsequent Stories intact. Only an explicit
        # measurement retry may discard the check cache, never a gate rejection.
        counts = s.setdefault("quality_retries", {})
        key = str(sid) + ":" + source
        if route == "human" or counts.get(key, 0) >= 2:
            response = ctx.ask("quality_intervention", feedback, ["answer", "retry"] if route == "human" else ["retry"],
                               {"phase": source if route == "human" else route, "result": result["decision"]})
            if response["action"] == "answer":
                return [item(source, sid, return_from=source, revision_of=ctx.item["id"],
                             feedback="Ответ пользователя · " + response["args"]["answer"])]
            counts[key] = 0
        counts[key] = counts.get(key, 0) + 1
        steps = []
        if route == "test_first":
            steps.append(item("test_first", sid, revise=True, feedback=feedback))
        if "verify" in s["phases"] and not (source == "review" and route == "human"):
            options = {}
            if route != "test_first":
                from .verify_routing import check_options
                options = check_options(ctx)
            steps.append(item("verify", sid, recheck=True, feedback=feedback, **options))
        if source == "review":
            steps.append(item("review", sid, feedback=feedback))
        steps[0]["return_from"] = source
        return steps

    def _route_review(self,ctx):
        state, step = ctx.state, ctx.item
        trigger = ctx.config['phases']['review']['settings']['trigger']
        if 'build' not in state['phases']:
            # There is no commit or hook in a read-only project review.
            if trigger == 'manual' and '' not in state['review_choice']:
                choice = ctx.ask('offer_review', 'Запустить ревью проекта?', ['review','skip'])
                state['review_choice'][''] = choice['action']
                if choice['action'] == 'skip':
                    step['transition_event'] = 'review_offer_resolved'
                    return []
            return None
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

    def _review_output(self,ctx,result,reviewer,*,stage=None,focus=None):
        routes = build_routing.for_review(ctx, reviewer, stage)
        if stage == "ocr_gate":
            from .ocr_gate import prompt as diagnosis_prompt
            prompt = diagnosis_prompt(reviewer, result)
        else:
            if ctx.phase == "approve":
                from .approval_evidence import compact
                result = compact(ctx, result)
            if ctx.phase == "verify" and result.get("decision", {}).get("follow_ups"):
                from .factory_followups import CHECK
                focus = CHECK + ("\n" + focus if focus else "")
            prompt = output_prompt(ctx, reviewer, dump(result), allow_scope=stage is None, build_routes=routes)
        if focus:
            prompt = Prompt([*prompt.parts, part("Границы проверки", "Судья", focus)])
        options = route_reasoning.clarification(ctx, routes, reviewer=True) if routes else {}
        if not routes and stage in (None, "build_route_gate") and ctx.phase in ("enrich","architect","plan","test_first","build","verify","review"):
            options = route_reasoning.clarification(ctx, (), reviewer=True, gate=True)
        answer=ctx.call(prompt,role='reviewer',reviewer=reviewer,stage=stage,**options)
        try:
            from .text_formats import handoff
            verdict=handoff(answer,"feedback")
            if verdict['verdict'] not in ('pass','reject'):
                raise ValueError()
        except (KeyError,ValueError,TypeError):
            raise ValueError('Reviewer returned an invalid verdict') from None
        return review_findings.details(verdict)

    def _gate(self,ctx,result):
        cfg=ctx.config['phases'][ctx.phase]['gate']
        mode=cfg['mode']
        feedback=None
        findings=False
        if ctx.phase == "verify":
            from .verify_routing import compact
            result = dict(compact(result), analysis=result["analysis"]) if mode == "human" else compact(result)
        if ctx.phase == 'build' and mode != 'off':
            result = dict(result, **{'implementation.md': ctx.read('implementation.md')})
            evidence = ctx.item.get("review_evidence")
            if evidence and evidence["tree"] == (ctx.state.get("snapshot") or {}).get("tree"):
                result["operator_observations_before_verify"] = evidence
        if mode in ('agent','hybrid'):
            settings = ctx.config["phases"][ctx.phase]["settings"]
            diagnosis = ctx.data.get("ocr_gate", {}).get("reviews", [])
            ctx.item['reviews'] = list(diagnosis)
            # A bare diagnosis has already been checked before the OCR decision.
            # A new context pack (including an owner edit) needs its own review.
            unchanged = (diagnosis and not settings["briefing"] and not settings["code_research"]
                         and settings.get("cause_analysis", "off") == "off"
                         and "owner_context" not in ctx.item)
            reviewers = [] if unchanged else (cfg['reviewers'] or ['judge'])
            if "judge" in reviewers and build_routing.for_review(ctx, "judge", None):
                reviewers = ["judge", *(name for name in reviewers if name != "judge")]
            for reviewer in reviewers:
                if ctx.phase in scope_review.DOCUMENTS and reviewer == "judge" and scope_review.enabled(ctx):
                    verdict = ctx.item.get("scope_verdict")
                    if verdict is None:
                        verdict = review_findings.checked(ctx, result, reviewer)
                        if verdict["verdict"] == "pass" and isinstance(result.get("text"), str):
                            scope_review.resolve_requirements(ctx, result, verdict)
                    verdict = scope_review.recheck(ctx, result, verdict)
                else:
                    verdict=review_findings.checked(ctx, result, reviewer)
                if verdict["verdict"]=="reject" and build_routing.for_review(ctx, reviewer, None):
                    verdict = build_routing.check_proposal(ctx, result, verdict, reviewers)
                issues.review(ctx, "gate", reviewer, verdict, iteration=ctx.item.get("edit_round", 0))
                ctx.item['reviews'].append(dict(verdict, reviewer=reviewer))
                findings=findings or bool(verdict.get('findings'))
                if verdict['verdict']=='reject':
                    if build_routing.for_review(ctx, reviewer, None):
                        return build_routing.rejection(ctx, verdict, mode)
                    feedback=str(verdict.get('feedback') or 'Reviewer rejected this output')
                    break
            if (feedback is None and ctx.phase == "enrich" and settings["enrichment"] == "human_edit"
                    and "owner_context" not in ctx.item):
                from .phase_content import edit_context
                edited = edit_context(ctx, result["text"])
                if edited != result["text"]:
                    result["text"] = edited
                    for entry in ctx.state["results"]:
                        if entry["attempt_id"] == ctx.item["id"]:
                            entry["result"] = result
                    ctx.item.pop("scope_verdict", None)
                    ctx.item.pop("scope_recheck", None)
                    ctx.item["edit_round"] = ctx.item.get("edit_round", 0) + 1
                    issues.revised(ctx, "gate", iteration=ctx.item["edit_round"])
                    ctx.artifact("context_pack.md", edited)
                    return self._gate(ctx, result)
        if feedback is None and mode in ('human','hybrid') and (
            ctx.phase!='architect' or cfg.get('human_condition','always')=='always' or findings or mode=='human'):
            question = 'Accept output from '+ctx.phase+'?'
            if ctx.phase in ("verify", "review") and result.get("decision"):
                question = f'Подтвердить решение {ctx.phase.capitalize()} → {result["decision"]["route"]}?'
            d=ctx.ask('gate',question, ['accept','reject'],{'result':result})
            issues.review(ctx, "gate", "human", dict(verdict=d["action"] if d["action"]=="reject" else "pass",
                          feedback=d["args"].get("feedback")), iteration=ctx.item.get("edit_round", 0))
            if d['action']=='reject':
                feedback=d['args'].get('feedback') or 'Human rejected this output'
            else:
                issues.waive(ctx, "gate")
        return feedback

    def _rejected(self,ctx,feedback):
        step=ctx.item
        if ctx.phase == "build" and (choice := step.get("build_choice")) and choice["route"] != "build":
            ctx.check_workspace()
            ctx.state.pop("verified_snapshot", None)
            return self._correction(ctx, feedback, start=choice["route"])
        if ctx.phase=='review':
            ctx.state['clean'][ctx.sid or '']=0
        cfg=ctx.config['phases'][ctx.phase]['gate']
        left=step.get('retries',cfg['max_retries'])
        result=step['result']
        def revise(remaining):
            replacement = item(ctx.phase, ctx.sid, feedback=feedback, retries=remaining,
                               return_from=ctx.phase, revision_of=step['id'])
            if "correction_decision" in step:
                replacement["correction_decision"] = step["correction_decision"]
            from .journal_tools import origin
            if original := origin(ctx):
                replacement["origin_attempt"] = original["attempt_id"]
            if ctx.phase == "enrich" and "ocr_report" in ctx.data:
                # A context revision neither reruns nor discards the independently reviewed diagnosis.
                replacement["data"] = {k:ctx.data[k] for k in ("ocr_report","ocr_gate","ocr_limits",
                                       "ocr_coverage","ocr_review_calls","knowledge_reads") if k in ctx.data}
            return [replacement]
        if left:
            return revise(left-1)
        actions=['accept','extend']
        if ctx.phase=='plan':
            actions+=['edit_accept','edit_review']
        d=ctx.ask('attempt_limit','Phase retry limit reached.',actions,
                  {'text':result.get('text',''),'feedback':feedback,'default_attempts':max(1,cfg['max_retries'])})
        args=d['args']
        if d['action']=='extend':
            count=args.get('attempts',max(1,cfg['max_retries']))
            return revise(count-1)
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
        issues.waive(ctx, 'gate')
        return None

    def _correction(self,ctx,feedback,*,start='build'):
        s=ctx.state
        initial=ctx.config['phases']['build']['settings']['max_corrections']
        left=s['counts'].get(ctx.sid,initial)
        decision=None
        if left<=0:
            actions=['extend']+(['architect'] if 'architect' in s['phases'] else [])
            d=ctx.ask('correction_limit','Correction allowance exhausted.',actions,
                      {'default_attempts':initial,'feedback':feedback})
            decision=d['action']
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
        steps = _return_steps(s['phases'], ctx.sid, start, ctx.phase, feedback)
        if decision:
            steps[0]["correction_decision"] = decision
        for followup in steps:
            if followup["phase"] in ("build","test_first",start):
                followup["origin_attempt"] = ctx.item["id"]
        return steps

    def _approve(self,ctx):
        from . import approval_evidence
        s=ctx.state
        settings=ctx.config['phases']['approve']['settings']
        reasons = [signal for signal in s['signals'] if signal in settings['triggers']]
        unresolved = any(r["result"].get("proof_warning") for r in current_outputs(s))
        if (not unresolved and not s.get('rework') and settings['condition']=='any_trigger' and not reasons
                and s.get("factory",{}).get("automation")!="auto"):
            return []
        phases=[p for p in s['phases'] if p in ('enrich','architect','plan','build')]
        ids=[story['id'] for story in s['stories']]
        details={'phases':phases,'stories':ids,'reasons':reasons,'results':current_outputs(s)}
        gate=ctx.config['phases']['approve']['gate']
        recommendations=ctx.item.get("approval_recommendations", []) if ctx.item.get("answers") else []
        issues.revised(ctx, "approval")
        # A recorded final decision also covers approvals opened by older engines.
        # Never dispatch a reviewer after the person has answered this attempt.
        if gate['mode'] in ('agent','hybrid') and not ctx.item.get('answers'):
            for reviewer in gate['reviewers'] or ['judge']:
                verdict=self._review_output(ctx,details,reviewer)
                reason=verdict.get('feedback')
                if not isinstance(reason,str) or not reason.strip():
                    raise ValueError('Approval recommendation from '+reviewer+' needs a reason in feedback')
                issues.review(ctx, "approval", reviewer, verdict)
                recommendations.append({
                    'reviewer':reviewer,
                    'model':gate['reviewer_models'].get(reviewer) or gate['model'],
                    'verdict':verdict['verdict'],
                    'feedback':reason.strip(),
                })
        ctx.item["approval_recommendations"] = recommendations
        details['recommendations']=recommendations
        if (not unresolved and s.get("factory",{}).get("automation")=="auto" and not reasons and not s.get("signals")
                and not s.get("rework") and gate["mode"] not in ("human","hybrid")
                and not issues.has_blockers(s)
                and all(r["verdict"]=="pass" for r in recommendations)
                and s.get("snapshot") and s.get("verified_snapshot")==s["snapshot"]
                and any(r["phase"]=="verify" and r["snapshot"]==s["snapshot"] and
                        r["result"].get("checks") and all(c.get("exit_code")==0 for c in r["result"]["checks"])
                        for r in current_outputs(s))
                and any(r["phase"]=="review" and r["snapshot"]==s["snapshot"] and not r["result"].get("defect")
                        and r["result"].get("judgments") and all(j["verdict"]=="pass" for j in r["result"]["judgments"])
                        for r in current_outputs(s))):
            approval_evidence.save(ctx, "accept", "auto", recommendations)
            ctx.checkpoint("auto_approved",{"text":"Проверки и Review пройдены на текущем дереве"})
            return []
        d=ctx.ask('approve','Accept the combined result of all stories?', ['accept','rework'],details)
        approval_evidence.save(ctx, d["action"], "human", recommendations, d.get("args"))
        if d['action']=='accept':
            issues.review(ctx, "approval", "human", {"verdict":"pass"})
            issues.waive(ctx, "approval")
            return []
        args=d['args']
        issues.review(ctx, "approval", "human", dict(verdict="reject",feedback=args.get("feedback")))
        targets=args.get('story_ids',ids)
        phase=args.get('phase','build')
        feedback=approval_evidence.rework_feedback(args, recommendations)
        steps=[]
        for sid in targets:
            start=args.get('return_phases',{}).get(sid,phase)
            steps.extend(_return_steps(s['phases'], sid, start, 'approve', feedback))
            s['counts'].pop(sid,None)
            s['clean'].pop(sid,None)
            s['review_choice'].pop(sid,None)
        s['rework']=True
        return steps+[item('approve')]

def _validate(d,action,args):
    details=d['details']
    if action=="investigate" and (not isinstance(args.get("note",""),str) or len(args.get("note",""))>1200):
        raise ValueError("Уточнение до 1200 символов.")
    if action == "resolve_scope":
        choices = args.get("choices")
        if (not isinstance(choices, list) or len(choices) != len(details["items"])
                or any(c not in ("keep", "drop") for c in choices)):
            raise ValueError("Выберите решение для каждого спорного требования.")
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
