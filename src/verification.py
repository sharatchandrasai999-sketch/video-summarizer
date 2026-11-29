"""Deterministic verification for a finished job (Phase 1).

Every check recomputes something from the stored job instead of
trusting it: the chunks are recomputed from the segments with the
real chunker, the cost total is recomputed from the recorded calls,
and the audit trail is replayed through the state machine. A check
that fails names the lie; verify_job returns one VerificationResult
and the pipeline fails the job when it does not pass.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .chunking import chunk_segments
from .llm_cost import cost_for_call
from .schemas import CheckResult, JobRecord, JobResult, VerificationResult
from .state_machine import check_audit_path


def check_chunk_recompute(
    segments: list[dict[str, Any]],
    chunks: list[dict[str, Any]],
    max_words: int,
    overlap_words: int,
) -> CheckResult:
    expected = chunk_segments(segments, max_words, overlap_words)
    if expected == chunks:
        return CheckResult(
            name="chunk_recompute",
            passed=True,
            detail=f"{len(chunks)} chunks recompute exactly",
        )
    return CheckResult(
        name="chunk_recompute",
        passed=False,
        detail=f"recorded {len(chunks)} chunks, recomputed {len(expected)}",
    )


def check_chunk_structure(chunks: list[dict[str, Any]]) -> CheckResult:
    for i, chunk in enumerate(chunks):
        words = len(chunk["text"].split())
        if chunk["words"] != words:
            return CheckResult(
                name="chunk_structure",
                passed=False,
                detail=f"chunk {i} claims {chunk['words']} words, text has {words}",
            )
        if chunk["end"] < chunk["start"]:
            return CheckResult(
                name="chunk_structure",
                passed=False,
                detail=f"chunk {i} ends before it starts",
            )
        if i and chunk["start"] < chunks[i - 1]["start"]:
            return CheckResult(
                name="chunk_structure",
                passed=False,
                detail=f"chunk {i} starts before chunk {i - 1}",
            )
    return CheckResult(
        name="chunk_structure",
        passed=True,
        detail=f"{len(chunks)} chunks, word counts and order ok",
    )


def check_segment_order(segments: list[dict[str, Any]]) -> CheckResult:
    """Whisper returns segments in time order. A segment that starts
    before the previous one did is corrupt input — and the chunker
    trusts the order, so recomputing with it would not catch it."""
    for i in range(1, len(segments)):
        if segments[i]["start"] < segments[i - 1]["start"]:
            return CheckResult(
                name="segment_order",
                passed=False,
                detail=f"segment {i} starts at {segments[i]['start']}s, "
                f"before segment {i - 1} at "
                f"{segments[i - 1]['start']}s",
            )
    return CheckResult(
        name="segment_order",
        passed=True,
        detail=f"{len(segments)} segments in time order",
    )


def check_transcript_present(result: JobResult) -> CheckResult:
    """A job with segments but no transcript text heard nothing.
    The pipeline fails when there are no segments at all; this
    catches the twin case, segments whose text is all empty."""
    if not result.segments:
        return CheckResult(
            name="transcript_present",
            passed=False,
            detail="no segments",
        )
    if not result.transcript.strip():
        return CheckResult(
            name="transcript_present",
            passed=False,
            detail="segments exist but the transcript is empty",
        )
    return CheckResult(
        name="transcript_present",
        passed=True,
        detail=f"transcript {len(result.transcript)} chars",
    )


def check_summary_structure(result: JobResult) -> CheckResult:
    if not result.summary.strip():
        return CheckResult(name="summary_structure", passed=False, detail="summary is empty")
    if not all(isinstance(p, str) for p in result.key_points):
        return CheckResult(
            name="summary_structure", passed=False, detail="key_points must all be strings"
        )
    for chapter in result.chapters:
        if not chapter.title.strip():
            return CheckResult(
                name="summary_structure", passed=False, detail="a chapter has no title"
            )
        if chapter.start is None and chapter.part is None:
            return CheckResult(
                name="summary_structure",
                passed=False,
                detail=f"chapter {chapter.title!r} has neither start nor part",
            )
    return CheckResult(
        name="summary_structure",
        passed=True,
        detail=f"summary {len(result.summary)} chars, "
        f"{len(result.key_points)} points, "
        f"{len(result.chapters)} chapters",
    )


def check_cost_total(result: JobResult) -> CheckResult:
    total = Decimal(0)
    for call in result.llm_calls:
        recomputed = cost_for_call(
            call.backend, call.model, call.prompt_tokens, call.completion_tokens
        )
        if recomputed is None:
            return CheckResult(
                name="cost_total",
                passed=False,
                detail=f"cost cannot be verified for {call.backend}/"
                f"{call.model}: add its price to src/llm_cost.py",
            )
        if call.cost_usd is None or call.cost_usd != recomputed:
            return CheckResult(
                name="cost_total",
                passed=False,
                detail=f"call to {call.model} records {call.cost_usd}, recomputed {recomputed}",
            )
        total += recomputed
    if result.total_cost_usd is None or result.total_cost_usd != total:
        return CheckResult(
            name="cost_total",
            passed=False,
            detail=f"total records {result.total_cost_usd}, calls sum to {total}",
        )
    return CheckResult(
        name="cost_total",
        passed=True,
        detail=f"{len(result.llm_calls)} calls sum to ${total}",
    )


def verify_job(job: dict[str, Any], max_words: int, overlap_words: int) -> VerificationResult:
    record = JobRecord.model_validate(job)
    if record.result is None:
        return VerificationResult(
            passed=False,
            checks=[
                CheckResult(name="has_result", passed=False, detail="job has no result to verify")
            ],
        )
    result = record.result
    segments = [s.model_dump() for s in result.segments]
    chunks = [c.model_dump() for c in result.chunks]
    ok, detail = check_audit_path(record.audit)
    checks = [
        check_segment_order(segments),
        check_transcript_present(result),
        check_chunk_recompute(segments, chunks, max_words, overlap_words),
        check_chunk_structure(chunks),
        check_summary_structure(result),
        check_cost_total(result),
        CheckResult(name="audit_path", passed=ok, detail=detail),
    ]
    return VerificationResult(passed=all(c.passed for c in checks), checks=checks)
