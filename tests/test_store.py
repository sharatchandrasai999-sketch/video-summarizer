"""Phase 5: the SQLite store and the review queue."""

from decimal import Decimal

import pytest

from src.store import (
    AlreadyDecidedError,
    NotFoundError,
    decide_review,
    get_job,
    list_jobs,
    list_review,
    queue_review,
    save_job,
    spend_today,
    would_exceed_daily_budget,
)

RESULT = {"summary": "s", "key_points": ["k"], "total_cost_usd": "0.0748"}


def _save(db, job_id="job-1", status="done", result=RESULT):
    return save_job(db, job_id, status, result)


def test_save_and_get_roundtrip(tmp_path):
    db = str(tmp_path / "videosum.db")
    _save(db)
    job = get_job(db, "job-1")
    assert job["status"] == "done"
    assert job["result"]["total_cost_usd"] == "0.0748"
    assert get_job(db, "missing") is None


def test_save_updates_status_without_resetting_created_at(tmp_path):
    db = str(tmp_path / "videosum.db")
    first = _save(db)
    updated = save_job(db, "job-1", "review", RESULT)
    assert updated["created_at"] == first["created_at"]
    assert updated["status"] == "review"


def test_list_jobs_filters_by_status(tmp_path):
    db = str(tmp_path / "videosum.db")
    _save(db, "job-1", "done")
    _save(db, "job-2", "review")
    assert [j["job_id"] for j in list_jobs(db, status="review")] == ["job-2"]
    assert len(list_jobs(db)) == 2


def test_queue_review_twice_returns_the_same_item(tmp_path):
    db = str(tmp_path / "videosum.db")
    first = queue_review(db, "job-1", ["ungrounded summary"])
    second = queue_review(db, "job-1", ["ungrounded summary"])
    assert first["id"] == second["id"]
    assert len(list_review(db)) == 1


def test_approve_ships_the_job_and_a_second_decision_is_409(tmp_path):
    db = str(tmp_path / "videosum.db")
    _save(db, "job-1", "review")
    item = queue_review(db, "job-1", ["ungrounded summary"])
    decided = decide_review(db, item["id"], "approve")
    assert decided["status"] == "decided"
    assert decided["decision"] == "approve"
    assert get_job(db, "job-1")["status"] == "done"
    with pytest.raises(AlreadyDecidedError):
        decide_review(db, item["id"], "reject")


def test_reject_fails_the_job(tmp_path):
    db = str(tmp_path / "videosum.db")
    _save(db, "job-1", "review")
    item = queue_review(db, "job-1", ["over budget"])
    decide_review(db, item["id"], "reject")
    assert get_job(db, "job-1")["status"] == "failed"


def test_decide_unknown_item_is_404(tmp_path):
    db = str(tmp_path / "videosum.db")
    with pytest.raises(NotFoundError):
        decide_review(db, 999, "approve")


def test_decide_with_a_bad_decision_is_rejected(tmp_path):
    db = str(tmp_path / "videosum.db")
    _save(db, "job-1", "review")
    item = queue_review(db, "job-1", ["r"])
    with pytest.raises(ValueError):
        decide_review(db, item["id"], "maybe")


def test_spend_today_counts_only_done_jobs(tmp_path):
    db = str(tmp_path / "videosum.db")
    _save(db, "job-1", "done", {"total_cost_usd": "0.0748"})
    _save(db, "job-2", "done", {"total_cost_usd": "0.1496"})
    _save(db, "job-3", "review", {"total_cost_usd": "0.50"})
    _save(db, "job-4", "done", {"total_cost_usd": None})
    assert spend_today(db) == Decimal("0.2244")
    assert would_exceed_daily_budget(Decimal("0.80"), db)
    assert not would_exceed_daily_budget(Decimal("0.70"), db)
