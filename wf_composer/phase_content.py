"""Read-only planning phases and the task decomposition exchange."""
import json
import re
from pathlib import Path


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


def proposal_prompt(task):
    return (
        'Decompose the following task into epics and stories. Return JSON only in the form '
        '{"epics":[{"id":"E1","title":"...","description":"...",'
        '"stories":[{"id":"S1","title":"...","description":"..."}]}]}. '
        'Give each epic and story a unique stable ID. Preserve IDs from the task.\n\n'
        + _text(task["prompt"], "Task prompt")
    )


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
        item["stories"] = [node(story) for story in epic["stories"]]
        hierarchy.append(item)
    return hierarchy


def propose_hierarchy(ctx):
    prompt = proposal_prompt(ctx.task) + "\n\nAccepted plan:\n" + ctx.read("plan.md")
    return parse_hierarchy(ctx.call(prompt))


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
    if len(set(questions)) != len(questions):
        raise ValueError("Interview contains duplicate questions")
    return questions


def _brief(ctx, settings, source):
    depth = settings["depth"]
    deep = depth in {"deep", "edge_cases"}
    minimum, maximum = (0, None) if deep else (1, 3) if depth == "short" else (5, 7)
    count = "every identified unresolved edge case" if deep else f"{minimum} to {maximum} distinct questions"
    questions = _questions(ctx.call(
        f"Interview the task owner about {count}. Return ONLY a JSON array of question strings, "
        f"one specific question per item.\n{source}"
    ), minimum, maximum)
    transcript = []
    while questions:
        opinions = []
        if settings["respondent"] == "ai_panel":
            agenda = "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1))
            for perspective in ("product owner", "engineer", "tester"):
                opinion = ctx.call(
                    f"Answer each interview question independently as the {perspective} on an AI panel. "
                    "Explain your assumptions and disagreements.\n"
                    + source + "\nPrior answers:\n" + "\n".join(transcript) + "\nQuestions:\n" + agenda
                )
                opinions.append(f"## {perspective}\n{_text(opinion, 'Panel response')}")
        for question in questions:
            if settings["respondent"] == "human":
                decision = ctx.ask("brief_answer", question, ["answer"], {"index": len(transcript) + 1})
                answer = decision["args"].get("answer")
            else:
                answer = ctx.call(
                    "Synthesize the panel's responses to this question. Give its consensus answer, "
                    "explicitly marking assumptions and unresolved disagreements.\n"
                    + source + "\n" + "\n\n".join(opinions) + "\nQuestion: " + question
                )
            transcript.append(f"### {question}\n\n{_text(answer, 'Interview answer')}")
        if not deep:
            break
        questions = _questions(ctx.call(
            "Assess all edge cases against the answers. Return ONLY a JSON array of specific follow-up "
            "questions for unresolved or newly identified edge cases. If all are addressed return [].\n"
            + source + "\n" + "\n\n".join(transcript)
        ))
    return "# Brief\n\n" + source + "\n\n" + "\n\n".join(transcript)


def _enrich(ctx, settings):
    task = _text(ctx.task["prompt"], "Task prompt")
    if settings.get("use_glossary"):
        root = _project(ctx)
        glossary = _file(root, root / ".wf-composer/glossary.md")
        if glossary:
            task += "\n\n## Project glossary\n" + glossary
    context = task
    if settings.get("briefing", True):
        context = _brief(ctx, settings, task)
        ctx.artifact("brief.md", context)
    rules = architecture_rules(ctx) if settings.get("use_kb") else ""
    if rules:
        context += "\n\n## Project architectural rules\n" + rules
    if settings.get("code_research"):
        context = _text(ctx.call(
            "Act as Code Researcher. Inspect the project's actual source files read-only. Produce a compact "
            "context_pack.md with affected paths and symbols, DDD Core/Supporting/Generic zones with "
            "evidence, architecture rules, and unresolved questions.\n"
            + context
        ), "Context pack")
    if settings.get("enrichment") == "human_edit":
        choice = ctx.ask("context_edit", "Review the context pack. You can add project files, links and notes.",
                         ["accept", "edit"], {"text": context})
        if choice["action"] == "edit":
            context = _text(choice["args"].get("text"), "Edited context")
    ctx.artifact("context_pack.md", context)
    return context


def _architect(ctx, settings, source):
    instructions = "Produce a technical design in Markdown grounded in the task and actual project."
    if settings.get("mermaid"):
        instructions += " Include a fenced mermaid diagram describing the design."
    if settings.get("use_kb"):
        source += "\n\n## Project architectural rules\n" + architecture_rules(ctx)
    design = _text(ctx.call(instructions + "\n\n" + source), "Architect design")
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
    source = ctx.task["prompt"] + "\n\n" + ctx.read("context_pack.md")
    if phase == "architect":
        return _architect(ctx, settings, source)
    if phase != "plan":
        raise ValueError(f"Unknown planning phase: {phase}")
    engine = settings["engine"].lower()
    if engine == "plan.md":
        engine = "markdown"
    root = Path(ctx.workspace).resolve()
    references = "\n\n".join(_file(root, root / p) for p in FRAMEWORK_FILES.get(engine, []))
    plan = _text(ctx.call(
        f"Planning engine: {engine}.\n{FRAMEWORKS[engine]}\n{references}\n"
        "Return the resulting plan as Markdown.\n\n" + source + "\n\n" + ctx.read("architecture.md")
    ), "Plan")
    ctx.artifact("plan.md", plan)
    return plan
