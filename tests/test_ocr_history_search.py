"""The history browser returns signals and stable references, never a document batch."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

import pytest

from wf_composer import factory_evidence, ocr_history_search, ocr_source, ocr_tools


def uid(n):
    return str(UUID(int=n))


def test_history_pages_do_not_fetch_text_until_selected(monkeypatch):
    reads = []
    origin = {"id": uid(1), "profile": "p"}

    def fetch(store, pid, args):
        reads.append(args)
        if args.get("history"):
            start = int(UUID(args.get("after_id", uid(1)))) + 1
            return [
                {"id": uid(i), "profile": "p", "text": "private", "status": "done"}
                for i in range(start, min(start + args["limit"], 26))
            ]
        assert len(args["ids"]) == 1
        return [
            {"id": args["ids"][0], "profile": "p", "text": "selected", "fields": {}}
        ]

    monkeypatch.setattr(ocr_source, "_read", fetch)
    data = {}
    reader = ocr_tools.Investigation(None, "p", origin, data=data)
    for bad in (
        {"after": 99},
        {"count": 0},
        {"mode": "stats", "count": 2},
        {"signal": "untrusted"},
        {"ids": [uid(2)]},
    ):
        assert "error" in reader("find_similar", bad)
    assert not reads
    result = reader("find_similar", {"count": 4})
    assert len(result["runs"]) == 4 and result["more"]
    assert "private" not in str(result) and "text" not in str(reader.last_read)
    assert reader.last_read["matches"] == 4
    assert data["ocr_opened"] == []
    second = reader("find_similar", {"count": 11, "after": result["next_after"]})
    assert second["next_after"] == 15
    assert reader("find_similar", {"count": 1})["runs"][0]["ref"] == 1
    ctx = SimpleNamespace(
        task={"ocr_run_id": uid(1), "project_id": "p"},
        engine=SimpleNamespace(store=None),
        state={"ocr_refs": list(reader.refs)},
        data=data,
    )
    assert not factory_evidence.similar(ctx, "p", "a", {})["available"]
    resumed = ocr_tools.reviewer_reader(ctx, "judge")
    last = resumed("find_similar", {"after": 15, "count": 9})
    assert last["next_after"] is None and len(last["runs"]) == 9
    assert all(r["history"] for r in reads)
    assert resumed("get_document", {"ref": 19})["text"] == "selected"
    assert reads[-1]["ids"] == [uid(20)]
    assert data["ocr_opened"] == [19]
    assert resumed.last_read["ref"] == 19 and "selected" not in str(resumed.last_read)
    assert "selected" not in str(ctx.state) and "selected" not in str(data)
    assert len(ctx.state["ocr_refs"]) == 25
    assert "error" in ocr_tools.reviewer_reader(ctx, "judge", ["find_similar"])(
        "find_similar", {}
    )


def test_profile_aggregates_count_runs_once_and_preserve_cursor_order(monkeypatch):
    sa = pytest.importorskip("sqlalchemy")
    from sqlalchemy.orm import Session, declarative_base

    base = declarative_base()

    class Run(base):
        __tablename__ = "runs"
        id = sa.Column(sa.String, primary_key=True)
        profile_id = sa.Column(sa.String)
        status = sa.Column(sa.String, default="done")
        finished_at = sa.Column(sa.DateTime)
        retry_count = sa.Column(sa.Integer, default=0)

    class Event(base):
        __tablename__ = "events"
        id = sa.Column(sa.Integer, primary_key=True)
        pipeline_run_id = sa.Column(sa.String)
        step_name = sa.Column(sa.String, default="quality_signal")
        status = sa.Column(sa.String)
        payload = sa.Column(sa.JSON)

    class Review(base):
        __tablename__ = "reviews"
        id = sa.Column(sa.Integer, primary_key=True)
        pipeline_run_id = sa.Column(sa.String)
        completed = sa.Column(sa.Boolean)

    engine = sa.create_engine("sqlite://")
    base.metadata.create_all(engine)
    compile(ocr_source._HISTORY, "history", "exec")
    with Session(engine) as db:
        db.add_all(
            Run(
                id=uid(i),
                profile_id="p" if i != 30 else "other",
                finished_at=datetime(2026, 1, 1, tzinfo=UTC) if i != 31 else None,
            )
            for i in range(1, 32)
        )
        for i in (1, 2, 2, 3, 30, 31):
            db.add(
                Event(
                    pipeline_run_id=uid(i),
                    status="vision_failed",
                    payload={"service": "correction"},
                )
            )
        db.add(
            Event(
                pipeline_run_id=uid(2),
                status="result_summary",
                payload={"review": True},
            )
        )
        db.add(
            Event(
                pipeline_run_id=uid(3),
                status="result_summary",
                payload={"review": False},
            )
        )
        db.add_all(
            Review(pipeline_run_id=uid(i), completed=i == 2) for i in (2, 2, 4, 30)
        )
        db.flush()
        monkeypatch.setattr(
            ocr_source,
            "_read",
            lambda store, pid, args: ocr_history_search.search(
                db, Run, Event, args, Review
            ),
        )
        reader = ocr_tools.Investigation(None, "p", {"id": uid(1), "profile": "p"})
        stats = reader("find_similar", {"mode": "stats"})["stats"]
        assert stats["runs"] == 28 and stats["correction_failed"] == 2
        assert stats["manual_review"] == 2 and stats["review_completed"] == 1
        assert stats["review_signal"] == 1 and stats["has_summary"] == 2
        assert reader.refs == [uid(1)] and reader.last_read["matches"] == 28
        assert (
            reader("find_similar", {"mode": "stats", "signal": "exhausted"})["stats"][
                "runs"
            ]
            == 0
        )
        page = reader("find_similar", {"count": 1, "signal": "correction_failed"})
        assert reader.refs[page["next_after"]] == uid(3)
        tail = reader(
            "find_similar",
            {"count": 1, "signal": "correction_failed", "after": page["next_after"]},
        )
        assert reader.refs[tail["runs"][0]["ref"]] == uid(2)
        assert not tail["more"]
        assert len(reader("find_similar", {"count": 50})["runs"]) == 28
        assert len(reader.refs) == 29
