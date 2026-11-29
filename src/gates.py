"""The gates a finished job must pass before it ships. (Phase 3)

Each gate is one check on the finished JobResult. The pipeline
runs them (through the policy) after verification: any gate that
fails routes the job to review instead of marking it done. A
reject stays a reject — the gates only run on jobs that produced
a result.

The budgets live here because the gates enforce them; the policy
imports them. The daily budget is declared but not enforced until
Phase 5's store can add up a day's spend.
"""

from __future__ import annotations

from decimal import Decimal

from .grounding import grounding_ratio, is_summary_copy, ungrounded_points
from .schemas import CheckResult, JobResult

PER_JOB_LIMIT_USD = Decimal("0.05")
DAILY_LIMIT_USD = Decimal("1.00")


def gate_summary_present(result: JobResult) -> CheckResult:
    passed = bool(result.summary.strip())
    return CheckResult(
        name="summary_present",
        passed=passed,
        detail="summary present" if passed else "empty summary",
    )


def gate_key_points(result: JobResult) -> CheckResult:
    if not result.key_points:
        return CheckResult(name="key_points", passed=False, detail="no key points")
    if len(set(result.key_points)) != len(result.key_points):
        return CheckResult(name="key_points", passed=False, detail="duplicate key points")
    return CheckResult(
        name="key_points",
        passed=True,
        detail=f"{len(result.key_points)} key points",
    )


def gate_grounding(result: JobResult) -> CheckResult:
    bad = ungrounded_points(result.key_points, result.transcript)
    if bad:
        return CheckResult(
            name="grounding",
            passed=False,
            detail=f"ungrounded key point: {bad[0][:60]!r}",
        )
    ratio = grounding_ratio(result.summary, result.transcript)
    if ratio < 0.5:
        return CheckResult(
            name="grounding",
            passed=False,
            detail=f"summary contains claims not in the transcript (grounding ratio {ratio:.2f})",
        )
    return CheckResult(
        name="grounding",
        passed=True,
        detail=f"summary grounding ratio {ratio:.2f}",
    )


def gate_not_a_copy(result: JobResult) -> CheckResult:
    if is_summary_copy(result.summary, result.transcript):
        return CheckResult(
            name="not_a_copy",
            passed=False,
            detail="summary is a copy of the transcript",
        )
    return CheckResult(name="not_a_copy", passed=True, detail="summary is not a copy")


def gate_chunks_within_limit(result: JobResult, max_words: int) -> CheckResult:
    for i, chunk in enumerate(result.chunks):
        if chunk.words > max_words:
            return CheckResult(
                name="chunks_within_limit",
                passed=False,
                detail=f"chunk {i} has {chunk.words} words, over the {max_words} limit",
            )
    return CheckResult(
        name="chunks_within_limit",
        passed=True,
        detail=f"{len(result.chunks)} chunks within {max_words} words",
    )


def gate_chapters_in_range(result: JobResult) -> CheckResult:
    if not result.segments:
        return CheckResult(name="chapters_in_range", passed=True, detail="no segments")
    transcript_end = max(s.end for s in result.segments)
    for chapter in result.chapters:
        if chapter.start is not None and (chapter.start < 0 or chapter.start > transcript_end):
            return CheckResult(
                name="chapters_in_range",
                passed=False,
                detail=f"chapter {chapter.title!r} starts at "
                f"{chapter.start}s, outside the "
                f"0-{transcript_end}s transcript",
            )
    return CheckResult(
        name="chapters_in_range",
        passed=True,
        detail=f"{len(result.chapters)} chapters in range",
    )


def gate_cost_verifiable(result: JobResult) -> CheckResult:
    passed = result.total_cost_usd is not None
    return CheckResult(
        name="cost_verifiable",
        passed=passed,
        detail="cost verified" if passed else "cost cannot be verified",
    )


def gate_budget(result: JobResult, limit: Decimal = PER_JOB_LIMIT_USD) -> CheckResult:
    if result.total_cost_usd is None:
        return CheckResult(name="budget", passed=True, detail="no cost to check against the budget")
    passed = result.total_cost_usd <= limit
    return CheckResult(
        name="budget",
        passed=passed,
        detail=f"cost ${result.total_cost_usd} within the ${limit} budget"
        if passed
        else f"cost ${result.total_cost_usd} exceeds the ${limit} per-job budget",
    )


def run_gates(result: JobResult, max_words: int) -> list[CheckResult]:
    return [
        gate_summary_present(result),
        gate_key_points(result),
        gate_grounding(result),
        gate_not_a_copy(result),
        gate_chunks_within_limit(result, max_words),
        gate_chapters_in_range(result),
        gate_cost_verifiable(result),
        gate_budget(result),
    ]
