"""SQLite store for jobs and the human review queue (Phase 5).

The JSON job files stay the source of truth for a job's status
and result (v0.1.0 behavior). This store is an index on top of
them: it is what the review queue and the dashboard read, and it
is what adds up a day's spend so the daily budget can be enforced.

Every operation opens its own short-lived connection. A shared
connection fails on Flask's worker threads (sqlite3
ProgrammingError) while the test client passes — the same bug the
ExtractEval smoke test caught, so it is not repeated here.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from .gates import DAILY_LIMIT_USD

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    result_json TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS review_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending',
    decision TEXT,
    reasons_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    decided_at TEXT
);
"""


class NotFoundError(LookupError):
    """A job or review item does not exist."""


class AlreadyDecidedError(ValueError):
    """A review item was already decided."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _connect(db_path: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def _job_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "job_id": row["job_id"],
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "result": json.loads(row["result_json"]) if row["result_json"] else None,
        "error": row["error"],
    }


def _item_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "job_id": row["job_id"],
        "status": row["status"],
        "decision": row["decision"],
        "reasons": json.loads(row["reasons_json"]),
        "created_at": row["created_at"],
        "decided_at": row["decided_at"],
    }


def save_job(
    db_path: str,
    job_id: str,
    status: str,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """Insert or update a job. created_at stays the first save, so a
    job decided days later still counts its spend on the day it ran."""
    now = _now()
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO jobs (job_id, status, created_at, updated_at,
                              result_json, error)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                status = excluded.status,
                updated_at = excluded.updated_at,
                result_json = excluded.result_json,
                error = excluded.error
            """,
            (
                job_id,
                status,
                now,
                now,
                json.dumps(result) if result is not None else None,
                error,
            ),
        )
        row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
    return _job_row(row)


def get_job(db_path: str, job_id: str) -> dict[str, Any] | None:
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
    return _job_row(row) if row else None


def list_jobs(db_path: str, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    with _connect(db_path) as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
    return [_job_row(r) for r in rows]


def queue_review(db_path: str, job_id: str, reasons: list[str]) -> dict[str, Any]:
    """Queue a job for review. Queueing the same job twice returns
    the existing item instead of a duplicate."""
    now = _now()
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO review_items (job_id, reasons_json, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(job_id) DO NOTHING
            """,
            (job_id, json.dumps(reasons), now),
        )
        row = conn.execute("SELECT * FROM review_items WHERE job_id = ?", (job_id,)).fetchone()
    return _item_row(row)


def list_review(db_path: str, status: str | None = None) -> list[dict[str, Any]]:
    with _connect(db_path) as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM review_items WHERE status = ? ORDER BY created_at DESC",
                (status,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM review_items ORDER BY created_at DESC").fetchall()
    return [_item_row(r) for r in rows]


def decide_review(db_path: str, item_id: int, decision: str) -> dict[str, Any]:
    """Approve ships the job, reject fails it. A second decision
    raises AlreadyDecidedError; an unknown item raises
    NotFoundError."""
    if decision not in ("approve", "reject"):
        raise ValueError(f"decision must be approve or reject, got {decision!r}")
    now = _now()
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM review_items WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"review item {item_id} not found")
        if row["status"] != "pending":
            raise AlreadyDecidedError(f"review item {item_id} already decided")
        conn.execute(
            "UPDATE review_items SET status = 'decided', decision = ?, decided_at = ? WHERE id = ?",
            (decision, now, item_id),
        )
        conn.execute(
            "UPDATE jobs SET status = ?, updated_at = ? WHERE job_id = ?",
            ("done" if decision == "approve" else "failed", now, row["job_id"]),
        )
        item = conn.execute("SELECT * FROM review_items WHERE id = ?", (item_id,)).fetchone()
    return _item_row(item)


def spend_today(db_path: str) -> Decimal:
    """What today's completed jobs cost. Only done jobs count, and
    only ones whose cost is known."""
    today = datetime.now(UTC).date().isoformat()
    total = Decimal(0)
    for job in list_jobs(db_path, status="done", limit=1000):
        if job["created_at"][:10] != today:
            continue
        result = job["result"] or {}
        cost = result.get("total_cost_usd")
        if cost is not None:
            total += Decimal(cost)
    return total


def would_exceed_daily_budget(cost: Decimal, db_path: str) -> bool:
    """True when today's spend plus this job's cost passes the $1.00
    daily budget."""
    return spend_today(db_path) + cost > DAILY_LIMIT_USD
