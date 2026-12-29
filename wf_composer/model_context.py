"""Compose model input once and retain the boundaries of its visible parts."""
import json
from contextlib import closing
from pathlib import Path

from .config import active_model_options
from .engine_storage import dump
from .knowledge import LOOKUP_LABEL, POLICY as KNOWLEDGE_POLICY

EVIDENCE_POLICY = json.loads((Path(__file__).parent / "static/evidence-policy.json").read_text("utf8"))
BRANCH_POLICY = json.loads((Path(__file__).parent / "static/branch-policy.json").read_text("utf8"))


def evidence_policy(*, ocr=False):
    """Same standard for every assignment, including calls outside the phase pipeline."""
    keys = ("general", "history", "priority", "ocr") if ocr else ("general", "history", "priority")
    return " ".join(EVIDENCE_POLICY[key] for key in keys)


BROWSER_INSTRUCTION = (
    'For an allowed documentation or application UI action, return only JSON, '
    'for example {"browser_use":{"op":"read","target":"app","selector":"h1"}}. '
    'Always include op and target (docs or app). Add only the fields for this operation: '
    'navigate takes url, read/inspect/click take selector, fill takes selector and value. '
    'Documentation supports navigate/read/inspect. Wait for the result before continuing. '
    'Otherwise return your normal result.'
)


def part(label, source, text, before='\n\n', artifact=None):
    return dict(label=label, source=source, text=text, before=before, artifact=artifact)


class Prompt(str):
    """Normal string for the runner, plus a lossless description for the inspector."""

    def __new__(cls, parts):
        pieces = [dict(p) for p in parts if p and p['text']]
        if pieces:
            pieces[0]['before'] = ''
        value = super().__new__(cls, ''.join(p['before'] + p['text'] for p in pieces))
        value.parts = pieces
        return value


_CONTROLS = {
    "Инструкция роли": "instruction", "Задача": "task", "Текст задачи": "task",
    "Текущая Story": "story", "Данные Story": "story", "Замечания": "feedback",
    "Правила проекта": "rules", LOOKUP_LABEL: "rules",
}


def _identity(piece):
    text = piece["text"].strip()
    if piece["label"] == "Задача":
        return text.removeprefix("Task: ").strip()
    if piece["label"] == "Выводы об архитектуре":
        return text.removeprefix("Code Researcher architecture findings:\n").strip()
    if piece["label"] in ("Текущая Story", "Данные Story"):
        story = text.removeprefix("Current story: ").removeprefix("Story:\n")
        return json.dumps(json.loads(story), sort_keys=True, ensure_ascii=False)
    return text


def assemble(parts, cfg, reviewer, *, flat_story=None):
    gate = any(p["label"] == "Результат фазы" for p in parts)
    recipient = "executor"
    if reviewer:
        recipient = ("gate:" if gate else "reviewer:") + reviewer
    disabled = cfg.get("input_exclusions", {}).get(recipient, [])
    included, rows, seen = [], [], {}
    for p in parts:
        # The assignment, its response contract and the output under review are required.
        key = None if p["label"] == "Результат фазы" else _CONTROLS.get(p["label"], p["artifact"])
        if not p["text"] and key not in ("feedback", "instruction"):
            continue
        row = dict(key=key, label=p["label"], source=p["source"])
        rows.append(row)
        if key in disabled or not p["text"]:
            row.update(disabled=key in disabled, empty=not p["text"])
            continue
        # Flat tasks use a synthetic Story containing two copies of the entire task.
        if flat_story and key == "story":
            compact = {"id": flat_story["id"] or "⟨ID задачи⟩"}
            if "task" in disabled:
                compact["description"] = flat_story["description"]
            p = dict(p, text="Current story: " + dump(compact))
        identity = _identity(p)
        if identity in seen:
            row["duplicate"] = seen[identity]
            continue
        row["index"] = seen[identity] = len(included)
        included.append(p)
    # Propagate the interpretation of cited evidence without reattaching the project catalog.
    if any("[kb:" in p["text"] for p in included) and not any(KNOWLEDGE_POLICY in p["text"] for p in included):
        label = "Категории базы знаний"
        rows.append(dict(key=None, label=label, source="Composer", index=len(included)))
        included.append(part(label, "Composer", KNOWLEDGE_POLICY))
    message = Prompt(included)
    message.assembly = dict(recipient=recipient, rows=rows)
    return message


def shared_enrich(phase):
    return phase.get("model_options", {}).get("executor", {}).get("session") == "continue"


def role_model(cfg, reviewer=None):
    if reviewer is None:
        return cfg["model"]
    gate = cfg["gate"]
    return gate.get("reviewer_models", {}).get(reviewer) or gate["model"]


def launch_roles(config, runner, *, project_root=None, ocr_notification=False, factory=False):
    """Report configured inheritance without starting agents or reading credentials."""
    import os
    from pathlib import Path
    import tomllib
    from .config import effective_phases, normalise_config, THINKING
    cfg = normalise_config(config)
    phases = cfg["phases"]
    default = getattr(runner, "default_model", None)
    try:
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        cli = tomllib.loads((home / "config.toml").read_text("utf-8-sig"))
    except (OSError, ValueError):
        cli = {}
    cli_model = cli.get("model")
    cli_effort = cli.get("model_reasoning_effort")
    from .factory_route import enabled as routing_enabled
    rows = []
    active = effective_phases(cfg)
    routing = routing_enabled(dict(factory=factory,phases=active))
    for phase in active:
        spec = phases[phase]
        gate, settings = spec["gate"], spec["settings"]
        recipients = []
        if phase == "review":
            if "build" in active:
                recipients.append(("executor", None))
            recipients.extend(("reviewer", r) for r in settings["roles"])
            if settings["adversarial"] and (settings["roles"] or "sast" in phases["verify"]["settings"]["checks"]):
                recipients.append(("reviewer", "adversarial"))
        elif phase == "enrich":
            calls = (routing or settings["briefing"] or settings["code_research"]
                     or settings.get("cause_analysis", "off") != "off"
                     or (ocr_notification and settings.get("ocr_agent")))
            if not calls and project_root and settings["use_kb"] and "rules" not in spec.get("input_exclusions",{}).get("executor",()):
                from .knowledge import snapshot
                book = snapshot(project_root)
                calls = bool(book["rules"] or book["legacy"])
            if calls:
                recipients.append(("executor", None))
        elif phase != "approve":
            recipients.append(("executor", None))
        if gate["mode"] in ("agent", "hybrid"):
            recipients.extend(("gate", r) for r in gate["reviewers"])
        if routing and phase=="enrich" and ("gate","judge") not in recipients:
            recipients.append(("gate","judge"))
        for kind, reviewer in recipients:
            recipient = kind + ":" + reviewer if reviewer else kind
            explicit = role_model(spec, reviewer)
            model = explicit or default
            pi = (model or "").startswith("pi/")
            params = model_parameters(cfg, phase, recipient, model)
            thinking = params.get("thinking")
            if not thinking and pi:
                levels = getattr(runner, "parameters", {}).get(model, {}).get("levels", [])
                if "medium" in levels:
                    thinking = "medium"
                elif len(levels) == 1:
                    thinking = levels[0]
            if not thinking and not pi and cli_effort in THINKING:
                thinking = cli_effort
            rows.append(dict(phase=phase, role=reviewer or "executor", kind=kind,
                             runtime="Pi" if pi else "Codex CLI", inherited=not explicit,
                             model=(model if model and model != "cli/default" else
                                    cli_model if isinstance(cli_model, str) else None),
                             thinking=thinking, auto="thinking" not in params))
    return rows


def stage_documents(phase, prompt, reviewer, stage):
    """Extra evidence for independent readers, identical in previews and execution."""
    if phase in ("architect", "plan", "test_first", "build", "verify", "review", "approve") and stage not in ("classification", "command"):
        yield "route.md", "Enrich"
    if phase in ("test_first","build","verify","review","approve") and stage not in ("environment_setup","command","classification"):
        yield "environment.json", "Подготовка окружения"
    if phase == "verify" and (stage in ("update_map", "verify_scope", "incident_replay", "verify_analysis") or reviewer):
        yield "implementation.md", "Build"
        yield "test_design.md", "Test-First / Verify"
    if ((phase == "verify" and (stage in ("verify_scope", "incident_replay", "verify_analysis") or reviewer))
            or phase == "review" or (phase == "build" and stage not in ("classification", "environment_setup"))):
        yield "test_paths.md", "Карта ветвлений Story"
    if (phase == "verify" and (stage in ("incident_replay", "verify_analysis") or reviewer)) or phase == "review":
        yield "check-scope.json", "Verify"
    if ((phase == "build" and stage != "classification")
            or (phase == "review" and reviewer in ("test_completeness", "adversarial"))):
        yield "test_design.md", "Test-First / Verify"
    if reviewer and stage != "scope_graph" and any(
            p["label"] == "Результат фазы" for p in getattr(prompt, "parts", ())):
        evidence = {"test_first": ("test_paths.md", "Test-First"),
                    "build": ("implementation.md", "Build"), "review": ("verify.json", "Verify")}
        if phase in evidence:
            yield evidence[phase]


def compose(config, prompts, phase, task, story, files, prompt, *, role='executor',
            reviewer=None, feedback='', browser=False, stage=None):
    key = phase if phase in config['phases'] else 'build'
    cfg = config['phases'][key]
    model = role_model(cfg, reviewer)
    ocr = bool(task.get("ocr_run_id"))
    verify = config["phases"].get("verify", {})
    first = config["phases"].get("test_first", {})
    map_enabled = verify.get("enabled") and verify.get("settings", {}).get("update_map")
    has_map = map_enabled or first.get("enabled") and first.get("settings", {}).get("cfg")
    rule = evidence_policy(ocr=ocr)
    if has_map:
        rule += "\n" + BRANCH_POLICY["story"]
        if ocr or config["phases"].get("enrich", {}).get("settings", {}).get("ocr_agent"):
            rule += " " + BRANCH_POLICY["ocr"]
        if not map_enabled and phase in ("verify", "review"):
            rule += " " + BRANCH_POLICY["read_only"]
    evidence = part("Основания решения", "Composer", rule)
    if stage == "environment_setup":
        layers = [part("Задача", "Task", "Task: " + task["prompt"]), evidence]
        if story:
            layers.append(part("Текущая Story", "JSON", "Current story: " + dump(story)))
        return assemble([*layers, *prompt.parts], cfg, None), model
    records = prompts.get(key, {})
    instruction = records.get(role, {})
    if role == 'reviewer':
        if reviewer:
            instruction = records.get('reviewer:' + reviewer) or instruction
    # These calls have their own contract and must not repeat a request to
    # implement code or write a plan in a read-only JSON/subject-line step.
    parts = []
    if phase != "complete" and stage not in ("classification", "decomposition", "route", "route_gate", "route_research", "update_map", "verify_scope", "incident_replay"):
        parts.append(part('Инструкция роли', reviewer or key, instruction.get('text', '')))
    parts.append(part('Задача', 'Task', 'Task: ' + task['prompt']))
    parts.append(evidence)
    if story:
        parts.append(part('Текущая Story', 'JSON', 'Current story: ' + dump(story)))
    # A concise proposal can cite upstream documents. Independent readers
    # need the same sources even before a Story exists.
    proposal = isinstance(prompt, Prompt) and any(p["label"] in ("Декомпозиция", "Принятый план")
                                                 for p in prompt.parts)
    sources = key in ("architect", "plan") and (reviewer is not None or proposal)
    if story or key == 'review' or sources:
        parts.append(part('context_pack.md', 'Контекст', files.get('context_pack.md'), artifact='context_pack.md'))
    if sources and key == "plan":
        parts.append(part('architecture.md', 'Architect', files.get('architecture.md'), artifact='architecture.md'))
    if key in ('test_first', 'build', 'verify', 'review'):
        for name, origin in [('plan.md', 'Plan'), ('architecture.md', 'Architect')]:
            parts.append(part(name, origin, files.get(name), artifact=name))
    for name, origin in stage_documents(phase, prompt, reviewer, stage):
        if name == "test_paths.md" and phase in ("verify", "review") and not has_map:
            continue
        value = files.get(name)
        if name == "environment.json" and value:
            try:
                profile = json.loads(value)
            except ValueError:
                profile = None
            if isinstance(profile, dict):
                summary = {k: profile[k] for k in ("status", "reason", "profile") if k in profile}
                summary["checks"] = [{k: row[k] for k in ("project","purpose","method","exit_code","artifact","path","excluded")
                                      if k in row} for row in profile.get("checks", []) if isinstance(row, dict)]
                if profile.get("installed") or profile.get("operations"):
                    summary["packages"] = [{k:rec[k] for k in ("project","package","requirement","version","status") if k in rec}
                                           for rec in [*profile.get("installed", []),
                                                       *(op.get("result", {}) for op in profile.get("operations", []))]]
                value = dump(summary)
            value = "Подготовка окружения · environment.json\n" + value
        parts.append(part(name, origin, value, artifact=name))
    if phase == "build" and stage not in ("classification", "environment_setup") and not reviewer and (
            files.get("test_paths.md") or map_enabled):
        parts.append(part("Карта ветвлений", "Build",
                          "Используй доступную карту Story как ориентир. Карту не изменяй. В сводке укажи, "
                          "какие переходы добавлены, изменены или удалены и в каких функциях."))
    if has_map and phase == "verify" and stage == "verify_scope":
        parts.append(part("Охват ветвлений", "Verify",
                          "По актуальной карте выбери тесты на каждый затронутый исход. В обосновании "
                          "отметь ветви без подходящего теста или проверки ожидаемого эффекта."))
    if map_enabled and phase == "verify" and (stage == "verify_analysis" or reviewer):
        parts.append(part("Сверка с картой", "Verify",
                          "Сопоставь исходы карты с кодом, утверждениями тестов и результатами на этой версии. "
                          "Для пробела назови ветвь, вход и ожидаемый эффект. Если нужны только тесты, "
                          "верни в Test-First, когда этот маршрут доступен. Ошибку реализации направь в Build. "
                          "Если ошибка только в карте, укажи конкретный переход для повторного Verify." if not reviewer else
                          "Независимо сверь карту с кодом, проверками и обоснованием маршрута. Найди пропущенные исходы."))
    if map_enabled and phase == "review" and story:
        parts.append(part("Сверка с картой", "Review",
                          "Сопоставь изменённые ветви кода, test_paths.md, утверждения тестов и результаты Verify. "
                          "Если ошибка в самой карте, укажи конкретное условие, путь в коде и пропущенный или "
                          "искажённый исход. При выборе маршрута для исправления карты верни Story в Verify "
                          "(route=verify), где первым этапом агент пересмотрит карту по замечанию. "
                          "Отличай это от дефекта реализации и нехватки тестов. Не подгоняй требования под код. "
                          "Пометки Composer.Verify связывают рёбра с измерениями C и участками базы B. "
                          "Независимо проверь ссылки по коду и тестам. Без привязки не означает дефект "
                          "или отсутствие покрытия. Оцени, какой исход фактически остался без проверки."))
    if key in ("review", "verify") and story and files.get("changes.json"):
        # Supply the files for this Story, without replaying Build's provisional check logs.
        changes = json.loads(files["changes.json"])
        scope = {k: changes[k] for k in ("changed_paths", "status", "evidence") if k in changes}
        if scope:
            parts.append(part("Изменения Build", "Build", dump(scope), artifact="changes.json"))
    if not isinstance(prompt, Prompt) or not any(p['label'] == 'Основание доработки' for p in prompt.parts):
        parts.append(part('Замечания', 'Возврат', feedback))
    if isinstance(prompt, Prompt):
        parts.extend([dict(p, before='\n\n') if not i else p for i, p in enumerate(prompt.parts)])
    else:
        parts.append(part('Задание ревьюеру' if reviewer else 'Задание', phase, prompt))
    if browser:
        parts.append(part('Работа с браузером', 'Build', BROWSER_INSTRUCTION))
    flat = story and story == dict(id=task.get("id"), title=task["prompt"], description=task["prompt"])
    return assemble(parts, cfg if key == phase else {}, reviewer, flat_story=story if flat else None), model


def model_parameters(config, phase, recipient, model):
    options = config.get("phases", {}).get(phase, {}).get("model_options", {}).get(recipient, {})
    if (model or "").startswith("pi/"):
        return active_model_options(options)
    return {k:v for k,v in options.items() if k in ("thinking", "timeout", "session")}


def describe(prompt, files, resumed):
    parts = prompt.parts if isinstance(prompt, Prompt) else [part('Запрос', 'Агент', prompt, '')]
    included = {p['artifact'] for p in parts}
    return dict(parts=parts, excluded=sorted(set(files) - included), resumed=resumed)


def recorded_request(store, run_id, phase, call_id=None, story_id=None, *, incoming=False, pi_home=None):
    """List invocations without sending every potentially large prompt to the UI."""
    with closing(store.connect()) as db:
        calls, completed = [], []
        for row in db.execute("""
            SELECT e.kind, e.phase, e.story_id, e.id, c.call_id, c.agent, c.model,
                   c.status, c.input_tokens, c.attempt_id, c.started_at,
                   json_extract(e.payload, '$.request.stage') AS stage,
                   json_extract(e.payload, '$.request.runtime') AS runtime,
                   json_type(e.payload, '$.request') IS NOT NULL AS captured
            FROM events e LEFT JOIN calls c ON c.run_id=e.run_id
                AND c.call_id=json_extract(e.payload,'$.call_id')
            WHERE e.run_id=? AND e.kind IN ('call_started','phase_completed','phase_rejected')
            ORDER BY e.id""", (run_id,)):
            if row['kind'] in ('phase_completed','phase_rejected'):
                completed.append(row['phase'])
            elif row['call_id']:
                calls.append({**dict(row), 'after': completed})
                completed = []
        if incoming:
            calls = [c for c in calls if c['phase'] == phase]
        if call_id:
            selected = next((c for c in calls if c['call_id'] == call_id), None)
            if not selected:
                raise ValueError('Вызов не относится к выбранному запуску.')
        else:
            transitions = [c for c in calls if phase in c['after']]
            own = [c for c in calls if c['phase'] == phase]
            candidates = own if incoming else transitions or own
            selected = next((c for c in candidates if story_id and c['story_id'] == story_id),
                            candidates[0] if candidates else None)
        data = None
        if selected and selected['captured']:
            raw = db.execute("SELECT json_extract(payload,'$.request') FROM events WHERE run_id=? AND id=?",
                             (run_id, selected['id'])).fetchone()
            data = json.loads(raw[0])
            if (pi_home and selected["status"]=="failed" and data.get("pi", {}).get("turns")
                    and "diagnostics" not in data["pi"]):
                from .pi_runner import recover_pi_failure
                details = db.execute("""SELECT r.workspace, c.started_at, c.finished_at FROM runs r
                    JOIN calls c ON c.run_id=r.run_id WHERE c.run_id=? AND c.call_id=?""",
                    (run_id, selected["call_id"])).fetchone()
                issue = recover_pi_failure(pi_home, *details, data)
                if issue:
                    data["pi"]["diagnostics"] = [issue]
            # A resumed session can span phases. Never send its raw identifier to the browser.
            usage = db.execute("""
                SELECT COUNT(*) AS calls, SUM(c.input_tokens) AS input_tokens,
                       SUM(c.output_tokens) AS output_tokens,
                       CASE WHEN COUNT(c.cached_input_tokens)=COUNT(*) THEN SUM(c.cached_input_tokens) END AS cached_input_tokens,
                       COUNT(*) != COUNT(c.input_tokens + c.output_tokens) AS partial,
                       MAX(NULLIF(sel.session_id, '') IS NOT NULL) AS session_known
                FROM calls sel JOIN calls c ON sel.run_id=c.run_id AND
                    (sel.call_id=c.call_id OR NULLIF(sel.session_id, '')=c.session_id)
                WHERE sel.run_id=? AND sel.call_id=?""", (run_id, selected["call_id"])).fetchone()
            totals = data["session_usage"] = dict(usage)
            if selected["status"]=="failed" and data.get("pi"):
                totals["partial"] = True
                # Older bridges lost the final counters but retained completed turns.
                if totals["calls"]==1:
                    for key in ("input_tokens","output_tokens","cached_input_tokens"):
                        values = [v[key] for v in data["pi"].get("usage",[]) if v and key in v]
                        if totals[key] is None and values:
                            totals[key] = sum(values)
    return dict(calls=calls, selected=selected, request=data)
