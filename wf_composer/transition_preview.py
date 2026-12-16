"""Read-only preview of a particular model invocation. No execution or API writes."""
from pathlib import Path
from types import SimpleNamespace

from . import phase_content as content, phase_quality as quality
from .config import PHASES, effective_phases, normalise_config
from .engine_storage import dump
from .model_context import compose, describe, model_parameters
from .phase_delivery import commit_prompt
from .pipeline import flatten, output_prompt
from .pi_runner import PiRunner, pi_tools
from .projects import get_project
from .settings import effective_prompts


def _context_pack(ctx, settings, notes):
    source = content.enrichment_source(ctx, settings)
    if settings["use_glossary"] and source == ctx.task["prompt"].strip():
        notes.append("Глоссарий пуст или отсутствует.")
    if settings["briefing"]:
        respondent = "человека" if settings["respondent"] == "human" else "агентов"
        source = f"# Brief\n\n{source}\n\n⟨Вопросы и ответы {respondent} · {settings['depth']}⟩"
    expanded = content.with_rules(ctx, source, settings)
    if settings["use_kb"] and expanded == source:
        notes.append("В базе знаний нет правил для добавления.")
    if settings["code_research"]:
        notes.append("Текст контекста подготовит агент по итогам исследования кода.")
        expanded = "⟨Результат исследования кода · context_pack.md⟩"
    if settings["enrichment"] == "human_edit":
        notes.append("Перед передачей человек сможет изменить контекст.")
    return expanded, source


def _preview_files(ctx, available, notes):
    files = {}
    phases = ctx.config["phases"]
    if "enrich" in available:
        settings = phases["enrich"]["settings"]
        files["context_pack.md"], brief = _context_pack(ctx, settings, notes)
        if settings["briefing"]:
            files["brief.md"] = brief
    elif not phases["enrich"]["enabled"]:
        for name in (".wf-composer/context_pack.md", "context_pack.md"):
            path = ctx.project_root / name
            if path.resolve().is_relative_to(ctx.project_root) and path.is_file():
                files["context_pack.md"] = path.read_text(encoding="utf-8")
                break
    if "architect" in available:
        diagram = " и диаграмма Mermaid" if phases["architect"]["settings"]["mermaid"] else ""
        files["architecture.md"] = f"⟨Техническое решение{diagram}⟩"
    if "plan" in available:
        files["plan.md"] = "⟨Принятый план · " + phases["plan"]["settings"]["engine"] + "⟩"
    if "test_first" in available:
        files["test_design.md"] = "⟨Описание тестов⟩"
        if phases["test_first"]["settings"]["cfg"]:
            files["test_paths.md"] = "⟨Схема тестов⟩"
    if "build" in available:
        files.update({"implementation.md":"⟨Итог реализации⟩", "changes.json":"⟨Изменения⟩"})
    if "verify" in available:
        settings = phases["verify"]["settings"]
        checks = ", ".join(settings["checks"]) or "без команд"
        files["verify.json"] = f"⟨Результаты Verify · {checks}⟩"
        if settings["post_code"] and not phases["test_first"]["enabled"]:
            files["test_design.md"] = "⟨Описание тестов⟩"
    if "review" in available:
        files["review.json"] = "⟨Заключение Review⟩"
    return files


def _assignment(ctx, reviewer, gate):
    target = ctx.phase
    if gate:
        result = "⟨Общие итоги по Story⟩" if target == "approve" else "⟨Результат фазы для проверки⟩"
        if not reviewer:
            raise ValueError("Выберите ревьюера для проверки результата.")
        if target in ("enrich", "architect", "plan"):
            artifact = {"enrich": "context_pack.md", "architect": "architecture.md", "plan": "plan.md"}[target]
            result = dump({"text": ctx.read(artifact)})
        elif target in ("review", "verify"):
            result = ctx.read(target + ".json") or result
        return output_prompt(ctx, reviewer, result)
    if target == "enrich":
        settings = ctx.config["phases"]["enrich"]["settings"]
        source = content.enrichment_source(ctx, settings)
        if settings["briefing"]:
            return content.enrichment_request(ctx, content.interview_prompt(settings, source)[0])
        if settings["code_research"]:
            return content.enrichment_request(ctx, content.research_prompt(content.with_rules(ctx, source, settings)))
    if target in ("architect", "plan"):
        return content.content_prompt(ctx, target)
    if target == "build":
        return quality.build_prompt(ctx)
    if target == "verify":
        settings = ctx.config["phases"]["verify"]["settings"]
        if not settings["post_code"] or ctx.config["phases"]["test_first"]["enabled"]:
            purpose = next((k for k in settings["checks"] if k != "sast"), "test")
            return quality.command_prompt(purpose, settings["language"])
    if target in ("test_first", "verify"):
        return quality.tests_prompt(ctx, paths=target == "test_first" and
                                    ctx.config["phases"][target]["settings"]["cfg"])
    if target == "review" and reviewer == "adversarial":
        evidence = ctx.read("verify.json") if ctx.story else None
        return quality.verdict_prompt(quality.challenge_prompt("⟨Заключения выбранных ревьюеров⟩", evidence))
    if target == "review" and reviewer:
        return quality.verdict_prompt(quality.review_prompt(ctx, reviewer, ctx.read("verify.json") or "{}"))
    if target == "complete":
        return commit_prompt("⟨Список изменённых файлов⟩")
    raise ValueError("Для этого шага нет запроса к модели.")


def preview(app, task, body):
    config = normalise_config(body.get("config"))
    phases = config["phases"]
    active = effective_phases(config)
    source, target = body.get("source"), body.get("target")
    scenario = body.get("scenario", "success")
    if source not in PHASES or target not in (*PHASES, "complete"):
        raise ValueError("Неизвестная фаза перехода.")
    if scenario not in ("success", "incoming", "next", "reject", "defect", "gate", "rework", "clean"):
        raise ValueError("Неизвестный сценарий перехода.")
    reviewer = body.get("reviewer")
    if reviewer is not None and not isinstance(reviewer, str):
        raise ValueError("Неизвестный ревьюер.")
    role = "reviewer" if reviewer else "executor"
    root = Path(get_project(app.store, task["project_id"])["path"]).resolve()
    ctx = SimpleNamespace(task=task, config=config, workspace=root, project_root=root, phase=target, story=None)
    notes = []
    boundary = PHASES.index(source) + (scenario != "incoming")
    available = [p for p in PHASES[:boundary] if p in active]
    if source == "build" and target in ("review", "approve", "complete") and "verify" in active:
        # A command-only Verify can complete before the next model call.
        available.append("verify")
    if scenario == "incoming" and target == "verify" and not body.get("gate"):
        verify = phases["verify"]["settings"]
        if not verify["post_code"] or phases["test_first"]["enabled"]:
            notes.append("Пример запроса на подбор команды. Известные команды запускаются без модели.")
    if target == "review" and body.get("gate") and "review" not in available:
        available.append("review")
    if target == "verify" and body.get("gate") and "verify" not in available:
        available.append("verify")
    if scenario == "next":
        available = [p for p in available if p in ("enrich","architect","plan")]
    if body.get("output"):
        if source != "enrich":
            raise ValueError("Неизвестный источник контекста.")
        return dict(files=_preview_files(ctx, ["enrich"], notes), notes=notes)
    files = _preview_files(ctx, available, notes)
    ctx.read = lambda name: files.get(name, "")
    if target in ("test_first","build","verify") or (target == "review" and "build" in active):
        tree = app.engine.hierarchy.get(task["id"])
        stories = flatten(tree["accepted"])
        if tree["draft"] is not None:
            notes.append("Учитывается только утверждённая иерархия. Есть черновик.")
        if stories:
            ctx.story = next((s for s in stories if s["id"] == body.get("story_id")), stories[0])
        else:
            plan = phases["plan"]["settings"]
            if "plan" in active and (plan["auto_slice"] or plan.get("decomposition_mode") == "manual"):
                ctx.story = dict(id="⟨ID⟩", title="⟨Название Story⟩", description="⟨Описание Story⟩")
            else:
                ctx.story = dict(id=task["id"], title=task["prompt"], description=task["prompt"])
        if (stories or ctx.story["id"] == "⟨ID⟩") and not ctx.read("context_pack.md"):
            notes.append("Для Story требуется context_pack.md. Включите Enrich или добавьте файл проекта.")
    prompts = app.settings.prompt_snapshot(task["project_id"])
    pending = body.get("pending", [])
    if not isinstance(pending, list):
        raise ValueError("Ожидается список инструкций.")
    for item in pending:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("phase","role","text")):
            raise ValueError("Некорректная инструкция.")
        prompts.setdefault(item["phase"], {})[item["role"]] = {"text":item["text"]}
    prompts = effective_prompts(prompts)
    feedback = {"defect":"⟨Замечания " + source.capitalize() + " для исправления⟩",
                "reject":"⟨Причина отклонения результата фазы⟩",
                "rework":"⟨Замечания при приёмке⟩"}.get(scenario, "")
    writing_tests = (target == "test_first" and phases[target]["settings"]["cfg"]
                     and not reviewer and body.get("step") == "tests")
    if writing_tests:
        files["test_paths.md"] = "⟨Граф путей Test-First⟩"
        prompt = quality.tests_prompt(ctx, graph=files["test_paths.md"])
    else:
        prompt = _assignment(ctx, reviewer, body.get("gate"))
    browser = target == "build" and role == "executor" and phases["build"]["settings"]["browser_tool"]
    command = target == "verify" and not reviewer and (not phases[target]["settings"]["post_code"] or phases["test_first"]["enabled"])
    if command:
        files = {}
        feedback = ""
    message, model = compose(config, prompts, target, task, ctx.story, files, prompt, role=role,
                             reviewer=reviewer, feedback=feedback, browser=browser)
    resumed = writing_tests or bool(ctx.story and role == "executor" and any(p in available for p in ("test_first", "build")))
    default_model = getattr(app.engine.runner, "default_model", None)
    model = model or default_model
    if resumed and scenario not in ("reject","defect") and target in ("build","verify"):
        previous = phases["test_first" if target == "build" else "build"]["model"] or default_model
        if model != previous and any((m or "").startswith("pi/") for m in (model, previous)):
            resumed = False
    options = model_parameters(config,target,message.assembly["recipient"],model)
    if command:
        options = dict(options, session="fresh")
        notes.append("Подбор команды запускается отдельно. Composer добавит сведения об окружении и доступных инструментах.")
    if options.get("session") == "fresh":
        resumed = False
    if resumed and role == "executor" and target in ("test_first", "build", "verify"):
        notes.append("Предпросмотр показывает полные документы. При запуске Composer проверит историю сессии "
                     "и сможет сослаться на уже переданные версии. Фактический состав виден в журнале.")
    if options.get("session") == "continue" and not resumed:
        notes.append("При повторном вызове того же получателя будет использована его сохранённая сессия.")
    result = dict(describe(message, files, resumed), model=model, notes=notes, assembly=message.assembly,
                  runtime="pi" if (model or "").startswith("pi/") else "cli", parameters=options)
    task_text = task["prompt"].strip()
    if any(row["key"] == "task" and row.get("disabled") for row in message.assembly["rows"]):
        for row in message.assembly["rows"]:
            if "index" in row and task_text and task_text in message.parts[row["index"]]["text"]:
                row["contains_task"] = True
    if (model or "").startswith("pi/"):
        from .pi_runner import pi_limits
        result["limits"] = pi_limits(options)
        writable = role == "executor" and (target == "build" or
            (target == "verify" and phases["verify"]["settings"]["post_code"] and not phases["test_first"]["enabled"]) or
            (target == "test_first" and (writing_tests or not phases[target]["settings"]["cfg"])))
        diff = not command and "build" in active and target in ("build", "verify", "review", "approve")
        disabled = tuple(options.get("disabled_tools", []))
        from .build_checks import purposes
        checks = purposes(config) if writable and target == "build" and "verify" in active and "run_check" not in disabled else ()
        result["tools"] = pi_tools(writable, diff, files, disabled, checks)
        if isinstance(app.engine.runner, PiRunner) and model.count("/") >= 2:
            try:
                result["pi"] = app.engine.runner.preview(root, model, writable, diff, tuple(sorted(files)), options.get("thinking"), disabled, checks)
                if "build" in active:
                    notes.append("Для предпросмотра взята папка проекта. При запуске Pi увидит путь рабочего дерева.")
            except (ValueError, OSError):
                notes.append("Не удалось собрать инструкции Pi. Проверьте установку SDK и выбранную модель.")
    return result
