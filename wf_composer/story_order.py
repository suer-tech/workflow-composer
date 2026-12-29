"""Execution order is independent of the order used to group stories on the board."""


def metadata(story):
    fields = {}
    if "depends_on" in story:
        deps = story["depends_on"]
        if not isinstance(deps, list) or not all(isinstance(d, str) and d.strip() for d in deps):
            raise ValueError("depends_on должен быть списком ID Story")
        fields["depends_on"] = list(dict.fromkeys(d.strip() for d in deps))
    if "requires_approval" in story:
        if type(story["requires_approval"]) is not bool:
            raise ValueError("requires_approval должен быть логическим значением")
        fields["requires_approval"] = story["requires_approval"]
    for key in ("requirement_ids", "test_ids", "decision_ids"):
        refs = story.get(key)
        if isinstance(refs, list):
            fields[key] = list(dict.fromkeys(x.strip() for x in refs if isinstance(x,str) and x.strip()))
    return fields


def ordered(tree):
    pending = [s for node in tree for s in node.get("stories", [node])]
    ids = {s["id"] for s in pending}
    if len(ids) != len(pending):
        raise ValueError("Story IDs must be unique")
    deps = {s["id"]: set(metadata(s).get("depends_on", [])) for s in pending}
    for key, parents in deps.items():
        missing = parents - ids
        if missing:
            raise ValueError(f"{key} — нет Story {', '.join(sorted(missing))}")
    result, done = [], set()
    while pending:
        for i, story in enumerate(pending):
            if deps[story["id"]] <= done:
                done.add(story["id"])
                result.append(pending.pop(i))
                break
        else:
            raise ValueError("Циклическая зависимость Story. Проверьте " +
                             ", ".join(s["id"] for s in pending))
    return result
