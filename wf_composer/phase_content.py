"""Read-only planning phases and the task decomposition exchange."""
import json
import re
from pathlib import Path

from .model_context import Prompt, part
from .revision import revision_prompt, apply_revision
from .story_order import metadata


FRAMEWORKS = {
    "markdown": "Write an actionable Markdown plan with ordered changes, target files and acceptance checks.",
    "bmad": "Use BMAD planning. Establish the product goal, constraints and architectural decisions. "
            "Decompose into epics and independently verifiable user stories. For each story provide "
            "acceptance criteria, development tasks, dependencies, and verification.",
    "openspec": "Use OpenSpec. Write a change proposal, design decisions, spec deltas (ADDED, "
                "MODIFIED, REMOVED requirements with WHEN/THEN scenarios), and an ordered tasks checklist.",
    "speckit": "Use Spec Kit. Check the project constitution, specify user scenarios and functional "
               "requirements, resolve research questions, plan data models and contracts, then order "
               "implementation tasks and independent tests by user story.",
    "superpowers": "Use Superpowers writing-plans. State the goal, architecture and stack. Divide work "
                   "into bite-sized tasks with exact files, failing test, minimal change, verification "
                   "command, and expected result for each step.",
}
FRAMEWORK_FILES = {
    "bmad": [".agents/skills/bmad-agent-po/SKILL.md"],
    "openspec": [".agents/skills/openspec-propose/SKILL.md", "openspec/AGENTS.md"],
    "speckit": [".specify/memory/constitution.md", ".specify/templates/plan-template.md"],
    "superpowers": [".agents/skills/writing-plans/SKILL.md"],
}


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must contain text")
    return value.strip()


def _json(text):
    raw = _text(text, "Agent response")
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", raw, re.DOTALL | re.IGNORECASE)
    return json.loads(fenced[1] if fenced else raw)


DOCUMENT_RULES = (
    "Scale the document to the actual change and risks. For one local fix prefer a few precise lines "
    "or one small table. Omit empty sections, generic advice, repeated summaries and unrelated scenarios. "
    "State each fact once. Cite earlier artifacts by name and stable IDs instead of copying them. "
    "Keep every requirement, exclusion, owner decision, unresolved risk, acceptance case and required format. "
    "Expand details wherever needed for a complex change."
)

# Share the sizing rules with Plan so that acceptance does not freeze oversized stories.
STORY_RULES = """Group related outcomes into Epics. Each Story runs its own enabled test, build and review phases.
- Give each Story one observable outcome that can be verified as soon as its prerequisites are done.
  Split work with independent failure conditions, acceptance checkpoints or owner permissions.
  Keep the implementation and its focused tests together. Merge fragments that only make sense together.
  A small task can be one Epic with one Story. Do not target a fixed count or create a Story per file or phase.
- Deliver the smallest useful end-to-end case early. Add a preparation Story only for evidence or a
  prerequisite that later work actually needs. For a defect, reproduce it with a minimal controlled case.
  Keep broad regression matrices, other integrations and comparative evaluation with the outcomes they verify.
  Distinguish baseline observations from the expected behavior after the fix.
- Keep the requested scope, existing contracts and exclusions. Do not silently add policies, limits,
  infrastructure or release work. Keep proposed options separate from approved requirements.
  Place an unresolved decision at the first Story it actually blocks. Distinguish permission to develop
  locally from permission to transfer data, run external trials or deploy."""

DECOMPOSITION_INSTRUCTION = """Decompose the following task into epics and stories. Return JSON only in the form
{"epics":[{"id":"E1","title":"...","description":"...","stories":[{"id":"S1","title":"...","description":"...","depends_on":[],"requires_approval":false}]}]}.
Use the language of the task for titles and descriptions. Use the supplied task and accepted plan when
available. Preserve their requirements, decisions and stable IDs. Give every node a unique ID.
When splitting an existing milestone, retain its ID as a reference and use distinct derived IDs.

""" + STORY_RULES + """

Write concise cards that can be read without opening the whole plan.
- Size each card to its outcome and risks. For a local fix, a few lines can cover the change,
  constraints and all checks. Do not copy the work log, implementation steps or full plan into a card.
- State the Epic outcome once. Use a short action title for each Story. In its description use short
  paragraphs separated by escaped newlines for the result, scope boundaries and acceptance checks.
  Include relevant requirement and test IDs when supplied. Specify an input or action and observable
  expected result, including critical failure cases. Reference shared constraints instead of copying
  the plan, long file lists or tests belonging to other stories.
- Always include depends_on with only direct prerequisite Story IDs, including across Epics.
  Use [] for independent work. Display order alone creates no dependency. Keep dependencies in this field.
  If a pilot must pass before expansion and a final comparison needs the expansion, create a pilot
  checkpoint before expansion and a separate comparison after it. Never make one Story do both.
- Always include boolean requires_approval. Set it to true for external data transfer, real-world
  trials, deployment or a missing owner decision blocking this Story. Name the exact decision needed.
  Separate actions that require different permissions. No approval is implied by the plan.

Before returning JSON, check silently that each required outcome has one primary owner and a measurable
check, that no requirement or exclusion was lost, and that no Story needs a future Story to pass.
Simulate execution from the roots. Fix missing references, cycles, redundant edges and contradictions
between the text and the graph. Every Story must be reachable and each Epic must contain a Story."""


def proposal_prompt(task):
    return DECOMPOSITION_INSTRUCTION + "\n\n" + _text(task["prompt"], "Task prompt")


def parse_hierarchy(text):
    result = _json(text)
    epics = result.get("epics") if isinstance(result, dict) else result
    if not isinstance(epics, list) or not epics:
        raise ValueError("Expected a non-empty list of epics")
    seen = set()

    def node(value):
        if not isinstance(value, dict):
            raise ValueError("Expected an epic or story object")
        item = {key: _text(value.get(key), key) for key in ("id", "title", "description")}
        if item["id"] in seen:
            raise ValueError(f"Duplicate hierarchy ID {item['id']}")
        seen.add(item["id"])
        return item

    hierarchy = []
    for epic in epics:
        item = node(epic)
        if not isinstance(epic.get("stories"), list) or not epic["stories"]:
            raise ValueError("Each proposed epic needs stories")
        item["stories"] = [dict(node(story), **metadata(story)) for story in epic["stories"]]
        hierarchy.append(item)
    return hierarchy


def propose_hierarchy(ctx):
    # compose() supplies the task as its own layer in a run.
    prompt = Prompt([part("Декомпозиция", "Plan", DECOMPOSITION_INSTRUCTION),
                     part("Принятый план", "Plan", "Accepted plan:\n" + ctx.read("plan.md"))])
    return parse_hierarchy(ctx.call(prompt, stage="decomposition"))


def _project(ctx):
    return Path(getattr(ctx, "project_root", None) or ctx.workspace).resolve()


def _file(root, path):
    resolved = path.resolve()
    if resolved != path or not resolved.is_file() or not resolved.is_relative_to(root):
        return ""
    return resolved.read_text(encoding="utf-8-sig")


def architecture_rules(ctx):
    root = _project(ctx)
    kb = root / ".wf-composer/kb"
    if kb.resolve() != kb:
        return ""
    sections = []
    for path in sorted(kb.rglob("*")):
        if path.suffix.lower() in {".md", ".txt", ".yaml", ".yml", ".json", ".toml"}:
            body = _file(root, path)
            if body:
                sections.append(f"## {path.relative_to(root).as_posix()}\n{body}")
    return "\n\n".join(sections)


def _questions(raw, minimum=0, maximum=None):
    value = _json(raw)
    if not isinstance(value, list) or len(value) < minimum or (maximum is not None and len(value) > maximum):
        raise ValueError("Interview response has the wrong number of questions")
    questions = [_text(question, "Interview question") for question in value]
    return list(dict.fromkeys(questions))


def enrichment_request(ctx, prompt):
    """Split the explicitly embedded source without altering the saved briefing."""
    task = ctx.task["prompt"].strip()
    instruction, separator, remainder = prompt.partition("\n" + task)
    if not separator:
        return prompt
    pieces = [part("Задание", "Enrich", instruction), part("Текст задачи", "Task", task, "\n")]
    if remainder.strip():
        pieces.append(part("Материалы Enrich", "Enrich", remainder.strip()))
    return Prompt(pieces)


def interview_prompt(settings, source):
    depth = settings["depth"]
    if depth == "adaptive":
        return ("Interview the task owner only when missing information materially changes acceptance, "
                "safety, scope or compatibility. Check the task and available project evidence first. "
                "Do not ask about optional improvements, implementation preferences or facts already established. "
                "Return ONLY a JSON array of up to 3 specific blocking question strings. "
                "Return [] if the task can proceed as written.\n" + source, 0, 3)
    deep = depth in {"deep", "edge_cases"}
    minimum, maximum = (0, None) if deep else (1, 3) if depth == "short" else (5, 7)
    count = "every identified unresolved edge case" if deep else f"{minimum} to {maximum} distinct questions"
    prompt = (f"Interview the task owner about {count}. Return ONLY a JSON array of question strings, "
              f"one specific question per item.\n{source}")
    return prompt, minimum, maximum


def _brief(ctx, settings, source):
    prompt, minimum, maximum = interview_prompt(settings, source)
    deep = maximum is None

    def ask_model(prompt, stage="briefing"):
        return ctx.call(enrichment_request(ctx, prompt), stage=stage)

    questions = _questions(ask_model(prompt), minimum, maximum)
    if not questions and settings["depth"] == "adaptive":
        if hasattr(ctx, "engine"):
            ctx.checkpoint("brief_skipped", {"text":"Нет вопросов, влияющих на выполнение задачи. Опрос пропущен."})
        return "# Brief\n\n" + source
    if settings["respondent"]=="ai_panel" and getattr(ctx,"state",{}).get("brief_policy"):
        from .briefing import panel
        return panel(ctx,settings,source,questions,deep)
    transcript = []
    rounds = 0
    while questions:
        if deep and settings["respondent"] == "ai_panel" and rounds >= 3:
            choice = ctx.ask("brief_round",
                f"Готово раундов: {rounds}. Получено ответов: {len(transcript)}. "
                f"Ещё вопросов: {len(questions)}. Передать их как открытые или провести ещё один раунд?",
                ["finish_brief", "more_questions"],
                {"text": "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1)), "rounds": rounds})
            if choice["action"] == "finish_brief":
                transcript.append("## Open questions for the task owner (not approved)\n\n"
                                  + "\n".join("- " + question for question in questions))
                break
        rounds += 1
        opinions = []
        if settings["respondent"] == "ai_panel":
            agenda = "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1))
            for perspective in ("product owner", "engineer", "tester"):
                opinion = ask_model(
                    f"Answer each interview question independently as the {perspective} on an AI panel. "
                    "Explain your assumptions and disagreements.\n"
                    + source + "\nPrior answers:\n" + "\n".join(transcript) + "\nQuestions:\n" + agenda, "panel_" + perspective.replace(" ", "_")
                )
                opinions.append(f"## {perspective}\n{_text(opinion, 'Panel response')}")
        for question in questions:
            if settings["respondent"] == "human":
                decision = ctx.ask("brief_answer", question, ["answer"], {"index": len(transcript) + 1})
                answer = decision["args"].get("answer")
            else:
                answer = ask_model(
                    "Synthesize the panel's responses to this question. Give its consensus answer, "
                    "explicitly marking assumptions and unresolved disagreements.\n"
                    + source + "\n" + "\n\n".join(opinions) + "\nQuestion: " + question, "synthesis"
                )
            transcript.append(f"### {question}\n\n{_text(answer, 'Interview answer')}")
        if not deep:
            break
        questions = _questions(ask_model(
            "Assess all edge cases against the answers. Return ONLY a JSON array of specific follow-up "
            "questions for unresolved or newly identified edge cases. If all are addressed return [].\n"
            + source + "\n" + "\n\n".join(transcript)
        ))
    return "# Brief\n\n" + source + "\n\n" + "\n\n".join(transcript)


def enrichment_source(ctx, settings):
    task = _text(ctx.task["prompt"], "Task prompt")
    if settings.get("use_glossary"):
        root = _project(ctx)
        glossary = _file(root, root / ".wf-composer/glossary.md")
        if glossary:
            task += "\n\n## Project glossary\n" + glossary
    return task


def with_rules(ctx, context, settings):
    rules = architecture_rules(ctx) if settings.get("use_kb") else ""
    if rules:
        context += "\n\n## Project architectural rules\n" + rules
    return context


def research_prompt(context):
    return (
        "Act as Code Researcher. Inspect the project's actual source files read-only. Produce a compact "
        "context_pack.md with affected paths and symbols, relevant DDD zones only where evidenced, "
        "applicable architecture rules and unresolved questions. Preserve the full original scope. Separate "
        "requirements, approved owner decisions, panel recommendations and unresolved issues. Write each "
        "optional addition as a standalone top-level bullet on one line. Keep it out of mandatory criteria. Include a matrix "
        "linking requirement IDs to evidence, decisions, planned checks and remaining gaps. "
        "The matrix may serve as the entire specification. Keep test mechanics and mandatory checks "
        "out of optional scope additions. " + DOCUMENT_RULES + "\n" + context
    )


def _enrich(ctx, settings):
    if getattr(ctx, "previous", None):
        instructions = [part("Задание", "Enrich",
            "Update context_pack.md using the original task and existing evidence. "
            "Do not repeat the interview, panel or research from scratch. "
            "Retain the distinction between requirements, recommendations and open decisions. "
            "Use brief.md for missing evidence when available. Resolve only the requested gaps. "
            "Return the entire revised context_pack.md in Markdown, without a change log or patch. " + DOCUMENT_RULES)]
        if settings.get("use_kb"):
            instructions.append(part("Правила проекта", "База знаний", architecture_rules(ctx)))
        if settings.get("use_glossary") and not ctx.previous["files"].get("brief.md"):
            instructions.append(part("Глоссарий", "Enrich", enrichment_source(ctx, settings)[len(ctx.task["prompt"]):]))
        prompt = revision_prompt(ctx, Prompt(instructions), "Preserve the existing document structure.")
        context = _text(apply_revision(ctx, ctx.call(prompt, stage="revision")), "Revised context pack")
    else:
        task = enrichment_source(ctx, settings)
        context = task
        if settings.get("briefing", True):
            context = _brief(ctx, settings, task)
            ctx.artifact("brief.md", context)
        context = with_rules(ctx, context, settings)
        if settings.get("code_research"):
            context = _text(ctx.call(enrichment_request(ctx, research_prompt(context)), stage="research"), "Context pack")
    if settings.get("enrichment") == "human_edit":
        choice = ctx.ask("context_edit", "Review the context pack. You can add project files, links and notes.",
                         ["accept", "edit"], {"text": context})
        if choice["action"] == "edit":
            context = _text(choice["args"].get("text"), "Edited context")
            if hasattr(ctx, "item"):
                ctx.item["owner_context"] = context
    ctx.artifact("context_pack.md", context)
    return context


def content_prompt(ctx, phase):
    settings = ctx.config["phases"][phase]["settings"]
    if phase == "architect":
        instruction = ("Produce a technical design in Markdown grounded in the task and actual project. "
                       "Describe the design delta, affected contracts and technical risks. " + DOCUMENT_RULES)
        if settings.get("mermaid"):
            instruction += " Include a fenced mermaid diagram describing the design."
        parts = [part("Задание архитектору", "Architect", instruction)]
    else:
        engine = settings["engine"].lower()
        if engine == "plan.md":
            engine = "markdown"
        root = Path(ctx.workspace).resolve()
        references = "\n\n".join(_file(root, root / p) for p in FRAMEWORK_FILES.get(engine, []))
        instruction = (f"Planning engine: {engine}.\n{FRAMEWORKS[engine]}\n{references}\n"
                       "Map requirement IDs to Story IDs and test IDs. Separate owner decisions from assumptions. "
                       "Combine related steps and checks in one mapping where possible. Return the resulting plan as Markdown. "
                       + DOCUMENT_RULES)
        if settings.get("auto_slice") and not getattr(ctx, "state", {}).get("hierarchical"):
            instruction += "\n\n" + STORY_RULES
        parts = [part("Правила планирования", engine, instruction)]
    parts.append(part("Текст задачи", "Task", ctx.task["prompt"]))
    for artifact, source in [("context_pack.md","Enrich"), ("architecture.md","Architect")]:
        if phase == "architect" and artifact == "architecture.md":
            continue
        text = ctx.read(artifact)
        if text:
            parts.append(part(artifact, source, text, artifact=artifact))
        else:
            parts[-1]["text"] += "\n\n"
    if phase == "architect" and settings.get("use_kb"):
        parts.append(part("Правила проекта", "База знаний", "## Project architectural rules\n" + architecture_rules(ctx)))
    return revision_prompt(ctx, Prompt(parts), "Return the complete revised Markdown document, not a patch.")


def _document(ctx, phase):
    options = {"stage": "revision"} if getattr(ctx, "previous", None) else {}
    return apply_revision(ctx, ctx.call(content_prompt(ctx, phase), **options))


def _architect(ctx, settings):
    design = _text(_document(ctx, "architect"), "Architect design")
    if settings.get("mermaid"):
        blocks = re.findall(r"(?mis)^[ \t]*```mermaid[ \t]*\r?\n(.*?)^[ \t]*```[ \t]*\r?$", design)
        if not any(block.strip() for block in blocks):
            raise ValueError("The design is missing its required Mermaid diagram")
    ctx.artifact("architecture.md", design)
    return design


def execute_content(ctx, phase):
    settings = ctx.config["phases"][phase]["settings"]
    if phase == "enrich":
        return _enrich(ctx, settings)
    if phase == "architect":
        return _architect(ctx, settings)
    if phase != "plan":
        raise ValueError(f"Unknown planning phase: {phase}")
    plan = _text(_document(ctx, "plan"), "Plan")
    ctx.artifact("plan.md", plan)
    return plan
