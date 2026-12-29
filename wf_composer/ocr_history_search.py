"""Runs inside the OCR container. No text, field values or private trace data."""

SIGNALS = (
    "manual_review",
    "review_completed",
    "review_signal",
    "correction_failed",
    "attempt_failed",
    "exhausted",
    "recovered",
)


def search(db, run, event, args, review):
    from sqlalchemy import and_, case, func, select, tuple_

    anchor = db.get(run, args["ids"][0])
    if not anchor:
        raise ValueError("Missing origin")
    criteria = [
        run.profile_id == anchor.profile_id,
        run.id != anchor.id,
        run.finished_at.is_not(None),
    ]
    marker = args.get("after_id")
    if marker:
        last = db.get(run, marker)
        if not last or last.profile_id != anchor.profile_id or not last.finished_at:
            raise ValueError("Invalid history cursor")
        criteria.append(
            tuple_(run.finished_at, run.id) < tuple_(last.finished_at, last.id)
        )

    # Multiple attempts and multiple signals in one processing count only once.
    conditions = {
        "manual_review": review.id.is_not(None),
        "review_completed": review.completed.is_(True),
        "review_signal": and_(
            event.status == "result_summary",
            event.payload["review"].as_boolean().is_(True),
        ),
        "correction_failed": and_(
            event.status == "vision_failed",
            event.payload["service"].as_string() == "correction",
        ),
        "attempt_failed": event.status == "attempt_failed",
        "exhausted": event.status == "exhausted",
        "recovered": event.status == "recovered",
    }
    summary = args.get("mode") == "stats"
    signal = args.get("signal", "all")
    if not summary and signal == "all":
        query = select(run.id, run.status, run.finished_at, run.retry_count).where(
            *criteria
        )
    else:
        sources = (
            select(
                run.id,
                run.status,
                run.finished_at,
                run.retry_count,
                *(
                    func.max(case((condition, 1), else_=0)).label(key)
                    for key, condition in conditions.items()
                ),
                func.max(case((event.status == "result_summary", 1), else_=0)).label(
                    "has_summary"
                ),
            )
            .outerjoin(
                event,
                and_(
                    event.pipeline_run_id == run.id, event.step_name == "quality_signal"
                ),
            )
            .outerjoin(review, review.pipeline_run_id == run.id)
            .where(*criteria)
            .group_by(run.id, run.status, run.finished_at, run.retry_count)
        )
        if signal != "all":
            sources = sources.having(
                func.max(case((conditions[signal], 1), else_=0)) == 1
            )
        if summary:
            table = sources.subquery()
            counts = select(
                func.count().label("runs"),
                func.min(table.c.finished_at).label("first"),
                func.max(table.c.finished_at).label("last"),
                *(
                    func.coalesce(func.sum(table.c[key]), 0).label(key)
                    for key in (*SIGNALS, "has_summary")
                ),
            ).select_from(table)
            row = db.execute(counts).mappings().one()
            return {
                k: v.isoformat() if k in ("first", "last") and v else v
                for k, v in row.items()
            }
        query = sources
    result = db.execute(
        query.order_by(run.finished_at.desc(), run.id.desc()).limit(args["limit"])
    )
    return [
        {
            "id": row.id,
            "profile": anchor.profile_id,
            "status": row.status,
            "finished": row.finished_at.isoformat(),
            "retries": row.retry_count,
        }
        for row in result
    ]
