"""What should happen to a finished job? (Phase 3)

The ground truth for the messy cases, computed by the real code.
Three verdicts:

- reject: the job cannot produce a summary at all (no speech, or the
  segments are malformed). The pipeline already fails these on its
  own; the policy names the reason.
- review: the job finished, but a human should look before it ships.
  The gates (src/gates.py) decide this: unverifiable or over-budget
  cost, ungrounded claims, a summary that is a copy of the
  transcript, chunks over the word limit, chapters outside the
  transcript, empty or duplicate key points, a failed verification.
- auto_approve: none of the above. Ships as-is.

The pipeline routes on this verdict, so the verdict is the single
source of truth for done / review / failed.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from .gates import DAILY_LIMIT_USD, PER_JOB_LIMIT_USD, run_gates
from .schemas import JobRecord
from .verification import verify_job

__all__ = ["DAILY_LIMIT_USD", "PER_JOB_LIMIT_USD", "verdict_for_job"]

Verdict = str  # "auto_approve" | "review" | "reject"


def verdict_for_job(
    job: dict[str, Any], max_words: int, overlap_words: int
) -> tuple[Verdict, list[str]]:
    try:
        record = JobRecord.model_validate(job)
    except ValidationError as exc:
        return "reject", [f"job record invalid: {exc.errors()[0]['msg']}"]
    result = record.result
    if result is None:
        return "reject", ["job has no result"]
    if not result.segments or not result.transcript.strip():
        return "reject", ["empty transcript: no speech in the audio"]

    reasons: list[str] = [gate.detail for gate in run_gates(result, max_words) if not gate.passed]

    verification = verify_job(job, max_words, overlap_words)
    if not verification.passed:
        failed = "; ".join(f"{c.name}: {c.detail}" for c in verification.checks if not c.passed)
        reasons.append(f"verification failed: {failed}")

    if reasons:
        return "review", reasons
    return "auto_approve", []
