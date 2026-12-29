"""Project and task progress calculated from the latest execution of each task."""
import json
from collections import defaultdict
from contextlib import closing


PROGRESS = {"backlog": 0, "enrich": 0, "architect": 0, "plan": 0,
            "test_first": 20, "build": 40, "verify": 60, "review": 80, "done": 100}

# The latest run supplies the task status. A project review has no Story transitions,
# so keep the previous run's progress unless Test-First was explicitly enabled.
LATEST = """WITH task_runs AS (
    SELECT run_id,task_id,created_at,rowid AS seq,
           json_extract(config_json,'$.phases.review.enabled') = 1
           AND json_extract(config_json,'$.phases.build.enabled') = 0 AS project_review,
           json_extract(config_json,'$.phases.test_first.enabled') AS writes_tests
    FROM runs WHERE project_id=?
), ranked AS (
    SELECT run_id,task_id,project_review,
        ROW_NUMBER() OVER (PARTITION BY task_id ORDER BY created_at DESC,seq DESC) AS rank,
        FIRST_VALUE(run_id) OVER (PARTITION BY task_id ORDER BY
            CASE WHEN project_review AND NOT writes_tests THEN 1 ELSE 0 END,
            created_at DESC,seq DESC) AS progress_id
    FROM task_runs
), latest AS (SELECT * FROM ranked WHERE rank=1)
"""


def project_workspace(store, project_id):
    with closing(store.connect()) as db:
        # Cards, counters and transitions must describe the same revision.
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
            raise KeyError(project_id)
        factory = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='factory_tasks'").fetchone():
            factory = dict(db.execute("SELECT task_id,state FROM factory_tasks WHERE project_id=?", (project_id,)))
        rows = db.execute(LATEST + """
            SELECT t.id,t.prompt,t.number,r.run_id,r.phase,r.status,r.story_id,r.revision,r.updated_at,
                   l.project_review,l.progress_id,p.status AS progress_status,
                   CASE WHEN l.progress_id!=l.run_id THEN json_extract(p.state_json,'$.stories') END AS previous,
                   COALESCE(d.draft_json,h.hierarchy_json,'[]') AS tree,
                   json_extract(r.state_json,'$.stories') AS stories
            FROM tasks t LEFT JOIN latest l ON l.task_id=t.id LEFT JOIN runs r ON r.run_id=l.run_id
            LEFT JOIN runs p ON p.run_id=l.progress_id
            LEFT JOIN engine_hierarchy h ON h.task_id=t.id
            LEFT JOIN engine_hierarchy_drafts d ON d.task_id=t.id
            WHERE t.project_id=? ORDER BY t.number""", (project_id, project_id)).fetchall()
        events = db.execute(LATEST + """
            SELECT e.run_id,e.story_id,e.phase,e.kind,
                   CASE e.kind WHEN 'started' THEN json_extract(e.payload,'$.phases')
                       WHEN 'decision' THEN json_extract(e.payload,'$.action')
                       WHEN 'waiting' THEN CASE json_extract(e.payload,'$.kind') WHEN 'offer_review'
                           THEN json_extract(e.payload,'$.details.stories') END END AS detail
            FROM latest l JOIN events e ON e.run_id IN (l.progress_id,l.run_id)
            WHERE e.kind IN ('started','transition','phase_started','phase_completed',
                             'review_deferred','waiting','decision')
            ORDER BY e.run_id,e.id""", (project_id,))
        history = defaultdict(dict)
        last_phase = {}
        build_runs = set()
        deferred = {}
        # The compact phase map describes the latest run. A project-only review
        # can use the preceding run for board positions, but never for its map.
        completed = defaultdict(lambda: defaultdict(set))
        pending_review = None
        for run, story, phase, kind, detail in events:
            if pending_review:
                # A transition straight back to Review starts another clean round.
                if kind != "transition" or pending_review != (run, story, phase):
                    completed[pending_review[0]]["review"].add(pending_review[1])
                pending_review = None
            if kind == "phase_completed":
                if phase == "review":
                    pending_review = (run, story, phase)
                else:
                    completed[run][phase].add(story)
            if kind == "started":
                enabled = json.loads(detail or "[]")
                if "build" in enabled:
                    build_runs.add(run)
                elif "review" in enabled:
                    enabled.remove("review")  # A project-wide review never advances a Story.
                last_phase[run] = next((p for p in reversed(enabled)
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
        if pending_review:
            completed[pending_review[0]]["review"].add(pending_review[1])
    tasks = []
    for row in rows:
        item = dict(row)
        if item["id"] in factory:
            item["factory"] = factory[item["id"]]
        epics = json.loads(item.pop("tree"))
        stories = [story["id"] for epic in epics for story in epic["stories"]]
        assigned = set(stories)
        run_stories = {story["id"] for story in json.loads(item.pop("stories") or "[]")}
        item["phase_passes"] = {
            phase: {"count": len(ids & run_stories), "whole": None in ids}
            for phase, ids in completed[item["run_id"]].items()
        }
        stories.extend(run_stories - assigned)
        run = item.pop("progress_id")
        status = item.pop("progress_status")
        previous = item.pop("previous")
        if previous is not None:
            run_stories.intersection_update(story["id"] for story in json.loads(previous))
        phases = {key: value for key, value in history[run].items() if key in run_stories}
        if item["story_id"] in run_stories and item["phase"] in PROGRESS:
            phases[item["story_id"]] = item["phase"]
        if status == "done" and run in build_runs:
            phases = dict.fromkeys(run_stories, "done")
        elif run not in build_runs or all(phases.get(s) == "done" for s in run_stories):
            # Individual stories may finish while another is being implemented.
            # A combined result still awaiting approval or delivery is provisional.
            for sid in run_stories:
                if phases.get(sid) == "done" or (run not in build_runs and sid not in phases):
                    phases[sid] = last_phase.get(run) or "backlog"
        item["project_review"] = bool(item["project_review"])
        item["planning_only"] = bool(run and run not in build_runs and not last_phase.get(run)
                                     and not item["project_review"])
        item.update(epic_count=len(epics), story_count=len(stories),
                    progress_sum=sum(PROGRESS.get(phases.get(s), 0) for s in stories),
                    story_phases=phases)
        tasks.append(item)
    return tasks
