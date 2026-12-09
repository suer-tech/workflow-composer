"""Project and task progress calculated from the latest execution of each task."""
import json
from collections import defaultdict
from contextlib import closing


PROGRESS = {"backlog": 0, "enrich": 0, "architect": 0, "plan": 0,
            "test_first": 20, "build": 40, "verify": 60, "review": 80, "done": 100}

LATEST = """WITH ranked AS (
    SELECT run_id, task_id, ROW_NUMBER() OVER (
        PARTITION BY task_id ORDER BY created_at DESC, rowid DESC) AS rank
    FROM runs WHERE project_id=?
), latest AS (SELECT run_id, task_id FROM ranked WHERE rank=1)
"""


def project_workspace(store, project_id):
    with closing(store.connect()) as db:
        # Cards, counters and transitions must describe the same revision.
        db.execute("BEGIN")
        rows = db.execute(LATEST + """
            SELECT t.id,t.prompt,t.number,r.run_id,r.phase,r.status,r.story_id,r.revision,
                   COALESCE(d.draft_json,h.hierarchy_json,'[]') AS tree,
                   json_extract(r.state_json,'$.stories') AS stories
            FROM tasks t LEFT JOIN latest l ON l.task_id=t.id LEFT JOIN runs r ON r.run_id=l.run_id
            LEFT JOIN engine_hierarchy h ON h.task_id=t.id
            LEFT JOIN engine_hierarchy_drafts d ON d.task_id=t.id
            WHERE t.project_id=? ORDER BY t.number""", (project_id, project_id)).fetchall()
        events = db.execute(LATEST + """
            SELECT e.run_id,e.story_id,e.phase,e.kind,
                   CASE e.kind WHEN 'started' THEN json_extract(e.payload,'$.phases')
                       WHEN 'decision' THEN json_extract(e.payload,'$.action')
                       WHEN 'waiting' THEN CASE json_extract(e.payload,'$.kind') WHEN 'offer_review'
                           THEN json_extract(e.payload,'$.details.stories') END END AS detail
            FROM latest l JOIN events e ON e.run_id=l.run_id
            WHERE e.kind IN ('started','transition','phase_started','phase_completed',
                             'review_deferred','waiting','decision')
            ORDER BY e.run_id,e.id""", (project_id,))
        history = defaultdict(dict)
        last_phase = {}
        deferred = {}
        for run, story, phase, kind, detail in events:
            if kind == "started":
                last_phase[run] = next((p for p in reversed(json.loads(detail or "[]"))
                                        if p in ("test_first", "build", "verify", "review")), None)
            if story and phase in PROGRESS:
                if kind in ("phase_started", "transition", "review_deferred"):
                    history[run][story] = phase
                elif kind == "phase_completed" and phase == last_phase.get(run):
                    history[run][story] = "done"
            if kind == "waiting" and detail:
                deferred[run] = json.loads(detail)
            if kind == "decision" and not story and phase == "review" and detail == "skip":
                history[run].update(dict.fromkeys(deferred.pop(run, []), "done"))
    tasks = []
    for row in rows:
        item = dict(row)
        epics = json.loads(item.pop("tree"))
        stories = [story["id"] for epic in epics for story in epic["stories"]]
        assigned = set(stories)
        run_stories = {story["id"] for story in json.loads(item.pop("stories") or "[]")}
        stories.extend(run_stories - assigned)
        phases = {key: value for key, value in history[item["run_id"]].items() if key in run_stories}
        if item["story_id"] in run_stories and item["phase"] in PROGRESS:
            phases[item["story_id"]] = item["phase"]
        if item["status"] == "done":
            phases = dict.fromkeys(run_stories, "done")
        item.update(epic_count=len(epics), story_count=len(stories),
                    progress_sum=sum(PROGRESS.get(phases.get(s), 0) for s in stories),
                    story_phases=phases)
        tasks.append(item)
    return tasks
