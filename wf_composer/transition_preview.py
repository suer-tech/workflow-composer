"""Read-only preview of a particular model invocation. No execution or API writes."""
from pathlib import Path
from types import SimpleNamespace

from . import knowledge, phase_content as content, phase_quality as quality, review_tools
from .config import PHASES, effective_phases, normalise_config
from .engine_storage import dump
from .model_context import assemble, compose, describe, model_parameters, role_model, shared_enrich, part
from .phase_delivery import commit_prompt
from .pipeline import flatten, output_prompt
from .pi_runner import PiRunner, pi_tools
from .projects import get_project
from .settings import effective_prompts


def _context_pack(ctx, settings, notes):
    source = content.enrichment_source(ctx, settings)
    if settings["use_glossary"] and source == ctx.task["prompt"].strip():
        notes.append("Глоссарий пуст или отсутствует.")
    if settings.get("ocr_agent"):
        source += "\n\n⟨Обезличенный результат диагностики OCR для уведомления⟩"
    if settings["briefing"]:
        respondent = "человека" if settings["respondent"] == "human" else "агентов"
        source = f"# Brief\n\n{source}\n\n⟨Вопросы и ответы {respondent} · {settings['depth']}⟩"
    expanded = source
    if settings["use_kb"] and not content.enrichment_rules(ctx):
        notes.append("В базе знаний нет правил для добавления.")
    elif content.selection_enabled(ctx, settings) and not settings.get("ocr_agent"):
        expanded += "\n\n⟨Выводы Enrich по применимым правилам и ссылки на источники⟩"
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
        if not ctx.task["id"] or ctx.task.get("ocr_run_id") or getattr(ctx, "factory", False):
            if settings.get("ocr_agent"):
                files["diagnosis.md"] = "⟨Диагноз, факты, ограничения и заключение судьи⟩"
            if any(phases[p]["enabled"] for p in ("architect", "plan", "test_first", "build", "verify", "review")):
                files["route.md"] = "⟨Выбранный маршрут, основания и решение проверяющего⟩"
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
        files.update({"implementation.md":"⟨Итог реализации⟩", "changes.json":dump({"changed_paths":["⟨Изменённые файлы Story⟩"]})})
    if "verify" in available:
        settings = phases["verify"]["settings"]
        if settings["update_map"]:
            files["test_paths.md"] = "⟨Карта ветвлений после сверки с реализацией⟩"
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
        elif target == "test_first":
            result = dump({"text":ctx.read("test_design.md"), "test_files":["⟨Файлы тестов⟩"]})
        elif target == "build":
            result = ctx.read("changes.json") or result
        elif target == "verify":
            result = dump(dict(checks=ctx.read("verify.json"),
                               decision=dict(route="⟨выбранная фаза⟩", reason="⟨обоснование исполнителя⟩")))
        elif target == "review":
            result = ctx.read("review.json") or result
        if target == "build" and reviewer == "judge":
            from .build_routing import choices
            active = [p for p, cfg in ctx.config["phases"].items() if cfg["enabled"]]
            return output_prompt(ctx, reviewer, result, build_routes=choices(active, active))
        return output_prompt(ctx, reviewer, result)
    if target == "enrich":
        settings = ctx.config["phases"]["enrich"]["settings"]
        source = content.enrichment_source(ctx, settings)
        if settings["briefing"]:
            return content.add_rules(ctx,content.enrichment_request(ctx, content.interview_prompt(settings, source)[0]),settings)
        if settings["code_research"]:
            return content.add_rules(ctx,content.enrichment_request(ctx, content.research_prompt(source)),settings)
    if target in ("architect", "plan"):
        return content.content_prompt(ctx, target)
    if target == "build":
        return quality.build_prompt(ctx)
    if target in ("test_first", "verify"):
        return quality.tests_prompt(ctx, paths=target == "test_first" and
                                    ctx.config["phases"][target]["settings"]["cfg"],
                                    graph=ctx.read("test_paths.md") if target == "verify" else None)
    if target == "review" and reviewer == "adversarial":
        evidence = ctx.read("verify.json") if ctx.story else None
        return quality.verdict_prompt(quality.challenge_prompt("⟨Заключения выбранных ревьюеров⟩", evidence, scoped=bool(ctx.story)))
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
    if task["id"]:
        from .factory_flow import pinned_prompts
        from contextlib import closing
        with closing(app.store.connect()) as db:
            pinned = pinned_prompts(db, task["id"])
    else:
        pinned = None
    ctx.factory = pinned is not None
    notes = []
    boundary = PHASES.index(source) + (scenario != "incoming")
    available = [p for p in PHASES[:boundary] if p in active]
    if source == "build" and target in ("review", "approve", "complete") and "verify" in active:
        # A command-only Verify can complete before the next model call.
        available.append("verify")
    verify = phases["verify"]["settings"]
    tests_after = target == "verify" and verify["post_code"] and not phases["test_first"]["enabled"]
    command = target == "verify" and not reviewer and body.get("step") == "command"
    setup = (not reviewer and body.get("step") == "environment_setup" and "verify" in active
             and verify["checks"] and target in ("test_first","build","verify"))
    scope = target == "verify" and not reviewer and body.get("step") == "verify_scope"
    mapping = target == "verify" and not reviewer and body.get("step") == "update_map"
    if mapping and not verify["update_map"]:
        return dict(inactive="Этап «Обновление карты ветвлений» выключен.")
    replay = target == "verify" and not reviewer and body.get("step") == "incident_replay"
    if replay and not verify.get("incident_replay"):
        return {"inactive": "Воспроизведение инцидента выключено."}
    analysis = target == "verify" and not replay and not mapping and not scope and not setup and not reviewer and not command and not (tests_after and body.get("step") == "tests")
    reviewing = target == "review" and not reviewer and body.get("step") == "review_analysis"
    if analysis and target not in available:
        available.append(target)
        notes.append("После проверок исполнитель выбирает маршрут. Полные журналы доступны по ссылкам.")
    if target in ("test_first","build","verify","review") and body.get("gate") and target not in available:
        available.append(target)
    if scenario == "next":
        available = [p for p in available if p in ("enrich","architect","plan")]
    if body.get("output"):
        if source != "enrich":
            raise ValueError("Неизвестный источник контекста.")
        return dict(files=_preview_files(ctx, ["enrich"], notes), notes=notes)
    files = _preview_files(ctx, available, notes)
    if target == "verify" and verify["update_map"] and (scope or command or body.get("step") == "tests"):
        files["test_paths.md"] = "⟨Карта ветвлений после сверки с реализацией⟩"
    if scope and tests_after:
        files["test_design.md"] = "⟨Описание тестов⟩"
    ctx.read = lambda name: files.get(name, "")
    if target in ("test_first","build","verify") or (target == "review" and "build" in active):
        tree = app.engine.hierarchy.get(task["id"]) if task["id"] else {"accepted": [], "draft": None}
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
    prompts = pinned or app.settings.prompt_snapshot(task["project_id"])
    pending = body.get("pending", [])
    if not isinstance(pending, list):
        raise ValueError("Ожидается список инструкций.")
    for item in pending:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("phase","role","text")):
            raise ValueError("Некорректная инструкция.")
        prompts.setdefault(item["phase"], {})[item["role"]] = {"text":item["text"]}
    if not pinned:
        prompts = effective_prompts(prompts)
    feedback = {"defect":"⟨Замечания " + source.capitalize() + " для исправления⟩",
                "reject":"⟨Причина отклонения результата фазы⟩",
                "rework":"⟨Замечания при приёмке⟩"}.get(scenario, "")
    classification = target == "build" and not reviewer and body.get("step") == "classification"
    writing_tests = (target == "test_first" and phases[target]["settings"]["cfg"]
                     and not reviewer and body.get("step") == "tests")
    enrich = phases["enrich"]
    settings = enrich["settings"]
    shared = target == "enrich" and not reviewer and shared_enrich(enrich)
    notice = target == "enrich" and not reviewer and settings.get("ocr_agent")
    collector = notice and body.get("step") == "ocr_agent"
    independent = target=="enrich" and not reviewer and body.get("step")=="independent"
    causal = target=="enrich" and not reviewer and body.get("step")=="cause_analysis"
    mode = settings.get("cause_analysis", "off")
    if (independent and mode!="independent") or (causal and mode=="off"):
        return dict(inactive="Этот этап анализа первопричины выключен.")
    research = notice and body.get("step") == "ocr_research" and settings["code_research"]
    default_model = getattr(app.engine.runner, "default_model", None)
    route_step = body.get("step") if target=="enrich" and body.get("step") in ("route","route_gate") else None
    access = review_tools.access(ctx, active, preview=True, analysis=analysis or replay or causal) if reviewer or route_step or analysis or replay or reviewing or causal else review_tools.Access()
    ocr_tools = bool(collector or (shared and research) or ((route_step or independent) and notice) or access.ocr)
    if "verify" in active and verify["checks"] and not setup and target in ("test_first","build","verify","review","approve"):
        files["environment.json"] = "⟨Команды, окружение, установленные пакеты и результаты сбора тестов⟩"
    if (analysis or replay or target == "verify" and reviewer or target == "review" and "verify" in active):
        files["check-scope.json"] = "⟨Охват изменений, выбранные тесты, линтер и обоснование⟩"
    if replay:
        from .incident_replay import assignment
        prompt = assignment({"source": "⟨Исходные данные и доступные замеры до и после исправления⟩"})
        notes.append("Отдельная сессия модели Verify. Выполняется при включённом переключателе.")
    elif mapping:
        prompt = quality.update_map_prompt(files.get("test_paths.md"), feedback)
        notes.append("Агент читает код и возвращает карту. При возврате из Review он получит последнюю версию карты и замечания.")
    elif scope:
        from .impact_scope import prompt as scope_prompt
        prompt = scope_prompt("⟨Изменения Story, импорты и зависимые модули⟩", "⟨Поддерживаемые команды⟩")
        notes.append("При возврате агент отдельно для каждой проверки выбирает запуск или результат из журнала этой Story. Пользовательские команды сохраняют заданный охват.")
    elif setup:
        from .environment_setup import prompt as setup_prompt
        prompt = setup_prompt({"sources":"⟨Манифесты и профили CI⟩", "checks":"⟨Команды проекта и результаты сбора тестов⟩"})
        notes.append("Исполнитель подготавливает окружение до первого этапа с проверками. Профиль используется во всех Story запуска.")
    elif reviewer == "adversarial" and target == "review" and ctx.story and not body.get("gate"):
        from .review_routing import choices_for
        choices = choices_for(active, available, update_map=verify["update_map"])
        challenge = quality.challenge_prompt("⟨Заключения выбранных ревьюеров⟩", ctx.read("verify.json"), scoped=True)
        prompt = quality.verdict_prompt(quality.arbiter_prompt(challenge, choices))
    elif reviewing:
        from .review_routing import choices_for, prompt as review_request
        prompt = review_request(choices_for(active, available, update_map=verify["update_map"]), {"judgments":"⟨Заключения ревьюеров⟩"},
                                {"checks":ctx.read("verify.json")} if "verify" in active else {})
    elif analysis:
        from .verify_routing import destinations, prompt as verify_prompt
        prompt = verify_prompt(destinations(active, available),
                               {"checks": ctx.read("verify.json"), "logs": "⟨verify-check-*.log⟩"},
                               follow_ups=not task.get("followup_key"))
    elif command:
        purpose = next((k for k in verify["checks"] if k != "sast"), "test")
        prompt = quality.command_prompt(purpose, verify["language"])
    elif route_step:
        from .factory_route import prompt as route_prompt
        proposal = {"route":"⟨маршрут⟩","diagnosis":"⟨диагноз⟩","reason":"⟨основание⟩",
                    "evidence":["⟨проверенные факты⟩"]} if reviewer else None
        parts = [part("Контекст Enrich","Принятый результат","⟨Итог Enrich⟩"),
                 part("Сопоставление","Composer","⟨Сравнение версий, статистика, похожие обработки⟩")]
        if settings.get("ocr_agent"):
            parts.append(part("Проверка исходных данных", "Enrich",
                              "⟨Диагноз, факты, ограничения и заключение судьи⟩", artifact="diagnosis.md"))
        prompt = route_prompt(parts, proposal, mode=settings.get("route_decider", "inherit"))
        notes.append("Отдельная сессия для выбора маршрута фабрики. Оценка контекста сама по себе не разрешает разработку.")
    elif target == "enrich" and body.get("step") == "ocr_gate" and settings.get("ocr_agent") and reviewer and body.get("gate"):
        from .ocr_gate import prompt as diagnosis_prompt
        prompt = diagnosis_prompt(reviewer, dict(verdict="⟨confirmed, uncertain или no_defect⟩",
            summary="⟨Обоснование диагноза⟩", evidence=["⟨Проверенные факты⟩"],
            observations="⟨Ревизии событий и результаты проверки полей без их значений⟩",
            gaps=["⟨Ограничения источника⟩"], round=1))
        notes.append("Проверка каждого диагноза до решения оператора или автозакрытия. Судья может сам запросить текст и трассировку через инструменты OCR.")
    elif independent:
        files = {}
        source = (content.ocr_request(settings, "⟨Текст, поля и этапы обработки из уведомления⟩", enrich).parts
                  if notice else [part("Текст задачи", "Task", content.enrichment_source(ctx, settings))])
        prompt = content.add_rules(ctx, content.causes.independent(source), settings)
        notes.append("Отдельная сессия до первого диагноза. Журнал и предыдущие заключения недоступны.")
    elif causal:
        files["research.md"] = "⟨Основное исследование⟩"
        if mode=="independent":
            files["independent.md"] = "⟨Независимое заключение⟩"
        prompt = content.add_rules(ctx, content.causes.synthesis(
            files["research.md"], files.get("independent.md", ""), ocr=bool(notice)), settings)
    elif collector:
        prompt = content.ocr_request(settings, "⟨Текст, поля и этапы обработки из уведомления⟩", enrich)
        prompt = content.add_rules(ctx, content.causes.ocr_path(prompt), settings)
        notes.append(("Начало совместной сессии Enrich." if shared else "Отдельная сессия OCR.") +
                     " Сбор выполняется только для задач из уведомлений.")
    elif research:
        context = content.enrichment_source(ctx, settings)
        if not shared:
            context += "\n\n⟨Сводка и вердикт диагностики OCR⟩"
        if settings["briefing"]:
            context += "\n\n⟨Материалы брифинга⟩"
        prompt = content.enrichment_request(ctx, content.ocr_research_prompt(context))
        prompt = content.add_rules(ctx,prompt,settings)
        notes.append("Уведомление, общая инструкция и диагностика остаются в истории сессии." if shared
                     else "Новая сессия получает сводку без исходных документов OCR.")
    elif target == "enrich" and not reviewer and (body.get("step") == "knowledge" or
            not settings["briefing"] and not settings["code_research"]):
        if not content.selection_enabled(ctx,settings):
            return dict(inactive="Нет доступных правил для отбора. Запрос к модели не требуется.")
        source_text = content.enrichment_source(ctx, settings)
        if settings["briefing"]:
            source_text += "\n\n⟨Материалы брифинга⟩"
        prompt = content.selection_request(ctx,source_text,settings)
        notes.append("Когда исследование кода выключено, Enrich отбирает правила отдельным запросом. "
                     "Для уведомлений OCR отбор входит в диагностику.")
    elif classification:
        files["implementation.md"] = "⟨Итог реализации⟩"
        prompt = quality.classification_prompt(["⟨Изменённые файлы Story⟩"])
        feedback = ""
        notes.append("Только при наличии правок. Исполнитель читает изменения без права записи.")
    elif writing_tests:
        files["test_paths.md"] = "⟨Граф путей Test-First⟩"
        prompt = quality.tests_prompt(ctx, graph=files["test_paths.md"])
    else:
        prompt = _assignment(ctx, reviewer, body.get("gate"))
    browser = not setup and target == "build" and not classification and phases["build"]["settings"]["browser_tool"]
    writable = not setup and role == "executor" and not classification and (target == "build" or
        (tests_after and not replay and not analysis and not command and not scope and not mapping) or
        (target == "test_first" and (writing_tests or not phases[target]["settings"]["cfg"])))
    if writable and review_tools.executor_trace(ctx, active, preview=True):
        selected = phases[target].get("model") or default_model
        prompt = review_tools.trace_assignment(prompt, pi=(selected or "").startswith("pi/"))
        ocr_tools = True
        notes.append("get_model_calls доступен только для исходной обработки после сбора данных OCR в Enrich.")
    if writable and target in ("test_first", "build") and "verify" in active:
        prompt, access = review_tools.cli_build_checks(config, prompt, phases[target].get("model") or default_model)
    if reviewer or route_step or analysis or replay or reviewing or causal:
        selected = (phases[target].get("model") if causal else role_model(phases[target], reviewer)) or default_model
        recipient = ("gate:" if body.get("gate") else "reviewer:") + reviewer if reviewer else "executor"
        muted = model_parameters(config, target, recipient, selected).get("disabled_tools", ())
        prompt = access.assignment(ctx, prompt, diagnosis=body.get("step")=="ocr_gate",
                                   pi=(selected or "").startswith("pi/"), disabled=muted)
        if access.ocr:
            notes.append("Инструменты OCR доступны только для задач, прошедших сбор данных по уведомлению.")
        if access.scratch and (selected or "").startswith("pi/"):
            notes.append("Правки проверяющего остаются во временном черновике. Composer проверяет исходную версию.")
    if command:
        files = {}
        feedback = ""
    if analysis or reviewing or (reviewer and (
            target == "review" and reviewer == "adversarial" or
            body.get("gate") and target not in ("approve", "complete"))):
        notes.append("При повторном решении Composer приложит ID отклонённых попыток. Для возврата "
                     "нужны обоснование и ссылка reviewed_attempt. После нескольких отклонений "
                     "и для возврата, и для принятия нужны сравнение и reviewed_attempts с ID "
                     "последней и хотя бы одной более ранней попытки.")
        if target == "build" and reviewer == "judge":
            notes.append("Судья выбирает маршрут после предыдущего отклонения в Build, Verify или Review "
                         "этой Story. Для Enrich нужен принятый контекст.")
    message, model = compose(config, prompts, target, task, ctx.story, files, prompt, role=role,
                             reviewer=reviewer, feedback=feedback, browser=browser,
                             stage="environment_setup" if setup else "classification" if classification else "update_map" if mapping else "verify_scope" if scope else "incident_replay" if replay else "verify_analysis" if analysis else
                             "review_analysis" if reviewing else "command" if command else route_step)
    resumed = classification or writing_tests
    kb_tool = knowledge.tool_enabled(ctx,message)
    if shared and (research or causal or (body.get("step") == "knowledge" and settings["briefing"])):
        resumed = True
        message = assemble([p for p in message.parts if p["label"] not in
                            ("Инструкция роли","Задача","Текст задачи","Правила проекта")], enrich, None)
        if kb_tool:
            notes.append("Общие правила уже в истории. Темы доступны через read_knowledge.")
    if collector and not shared:
        model = settings.get("ocr_model") or model
    model = model or default_model
    options = model_parameters(config,target,message.assembly["recipient"],model)
    if options.get("session") == "continue" and ctx.story and role == "executor":
        resumed = resumed or any(p in available for p in ("test_first", "build"))
    if resumed and not classification and scenario not in ("reject","defect") and target in ("build","verify"):
        previous = phases["test_first" if target == "build" else "build"]["model"] or default_model
        if model != previous and any((m or "").startswith("pi/") for m in (model, previous)):
            resumed = False
    if independent or route_step or mapping or scope or replay or analysis or reviewing or (target == "verify" and reviewer) or (target == "enrich" and not reviewer and not shared):
        options = dict(options, session="fresh")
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
    from .journal_tools import permissions, assignment
    journal = permissions(config, target, "command" if command else body.get("step"), message.assembly["recipient"])
    message = assignment(message, journal, pi=(model or "").startswith("pi/"), rework=bool(feedback))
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
        diff = not setup and not command and "build" in active and (target in ("build", "verify", "review", "approve")
                                                        or (reviewer and target=="test_first"))
        disabled = tuple(options.get("disabled_tools", []))
        from .build_checks import purposes
        checks = purposes(config) if writable and target in ("test_first", "build") and "verify" in active else access.checks
        if "run_check" in disabled:
            checks = ()
        result["tools"] = pi_tools(writable, diff, files, disabled, checks, ocr=ocr_tools, knowledge=kb_tool, scratch=access.scratch, journal=journal)
        if isinstance(app.engine.runner, PiRunner) and model.count("/") >= 2:
            try:
                result["pi"] = app.engine.runner.preview(root, model, writable, diff, tuple(sorted(files)), options.get("thinking"), disabled, checks, ocr=ocr_tools, knowledge=kb_tool, scratch=access.scratch,journal=journal)
                if "build" in active:
                    notes.append("Для предпросмотра взята папка проекта. При запуске Pi увидит путь рабочего дерева.")
            except (ValueError, OSError):
                notes.append("Не удалось собрать инструкции Pi. Проверьте установку SDK и выбранную модель.")
    return result
