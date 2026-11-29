"""Phase 1: schemas, state machine, cost math, verification, telemetry."""

from decimal import Decimal

import pytest

from src.jobs import JobStore
from src.llm_cost import cost_for_call
from src.schemas import JobResult
from src.state_machine import (
    InvalidTransitionError,
    check_audit_path,
    transition,
)
from src.telemetry import LatencyTracker
from src.verification import (
    check_chunk_recompute,
    check_chunk_structure,
    check_cost_total,
    verify_job,
)


def _segs():
    return [
        {"start": 0.0, "end": 5.0, "text": "one two three four five"},
        {"start": 5.0, "end": 10.0, "text": "six seven eight nine ten"},
    ]


def _chunks():
    from src.chunking import chunk_segments

    return chunk_segments(_segs(), max_words=1200, overlap_words=100)


def _result():
    return JobResult(
        summary="A short summary.",
        key_points=["first point", "second point"],
        chapters=[{"title": "Intro", "start": 0.0}],
        transcript="one two three four five six seven eight nine ten",
        segments=_segs(),
        chunks=_chunks(),
        strategy="map_reduce",
        llm_calls=[
            {
                "backend": "mock",
                "model": "mock",
                "cost_usd": Decimal(0),
                "duration_s": 0.0,
            }
        ],
        total_cost_usd=Decimal(0),
    )


def _job():
    return {
        "job_id": "abc123",
        "filename": "clip.mp4",
        "strategy": "map_reduce",
        "status": "done",
        "progress": 100,
        "created_at": 0.0,
        "error": None,
        "result": {
            "summary": "A short summary.",
            "key_points": ["first point", "second point"],
            "chapters": [{"title": "Intro", "start": 0.0}],
            "transcript": "one two three four five six seven eight nine ten",
            "segments": _segs(),
            "chunks": _chunks(),
            "strategy": "map_reduce",
            "llm_calls": [
                {
                    "backend": "mock",
                    "model": "mock",
                    "cost_usd": "0",
                    "duration_s": 0.0,
                }
            ],
            "total_cost_usd": "0",
        },
        "audit": [
            "abc123: QUEUED",
            "queued -> extracting",
            "extracting -> transcribing",
            "transcribing -> summarizing",
            "summarizing -> done",
        ],
    }


def test_state_machine_legal_path():
    assert transition("queued", "extracting") == "extracting"
    assert transition("summarizing", "done") == "done"
    assert transition("done", "done") == "done"  # idempotent


def test_state_machine_illegal_raises():
    with pytest.raises(InvalidTransitionError):
        transition("done", "extracting")
    with pytest.raises(InvalidTransitionError):
        transition("queued", "done")
    with pytest.raises(InvalidTransitionError):
        transition("failed", "queued")


def test_audit_path_replays():
    ok, detail = check_audit_path(_job()["audit"])
    assert ok, detail
    assert detail.endswith("done")


def test_audit_path_catches_a_jump():
    ok, detail = check_audit_path(
        [
            "abc123: QUEUED",
            "queued -> transcribing",  # skipped extracting
        ]
    )
    assert not ok
    assert "transcribing" in detail or "illegal" in detail


def test_job_store_records_audit_and_enforces_transitions(tmp_path):
    store = JobStore(str(tmp_path))
    job_id = store.create("clip.mp4", "map_reduce")
    job = store.get(job_id)
    assert job["audit"] == [f"{job_id}: QUEUED"]
    store.update(job_id, status="extracting", progress=5)
    store.update(job_id, status="transcribing", progress=25)
    job = store.get(job_id)
    assert job["audit"][-1] == "extracting -> transcribing"
    with pytest.raises(InvalidTransitionError):
        store.update(job_id, status="done")  # must go via summarizing


def test_cost_math_free_and_unknown():
    assert cost_for_call("mock", "mock", None, None) == Decimal(0)
    assert cost_for_call("vllm", "any-model", 100, 50) == Decimal(0)
    assert cost_for_call("groq", "openai/gpt-oss-120b", 1000, 500) == Decimal(0)
    # llama-3.3 is priced since Phase 2 ($0.59 / $0.79 per 1M tokens)
    assert cost_for_call("groq", "llama-3.3-70b-versatile", 1000, 500) == Decimal("0.000985")
    assert cost_for_call("groq", "llama-4-scout-17b-16e-instruct", 1000, 500) is None
    assert cost_for_call("groq", "openai/gpt-oss-120b", None, 500) is None


def test_chunk_recompute_passes_on_real_chunks():
    assert check_chunk_recompute(_segs(), _chunks(), 1200, 100).passed


def test_chunk_recompute_catches_a_lie():
    chunks = _chunks()
    chunks[0]["words"] += 1  # tampered word count
    assert not check_chunk_recompute(_segs(), chunks, 1200, 100).passed


def test_chunk_structure_catches_bad_word_count():
    chunks = _chunks()
    chunks[0]["words"] = 999
    result = check_chunk_structure(chunks)
    assert not result.passed
    assert "999" in result.detail


def test_cost_total_catches_a_lie():
    result = _result()
    result.total_cost_usd = Decimal("0.50")  # calls sum to 0
    assert not check_cost_total(result).passed


def test_cost_total_catches_unverifiable_model():
    result = _result()
    result.llm_calls[0].model = "llama-3.3-70b-versatile"
    result.llm_calls[0].backend = "groq"
    result.llm_calls[0].prompt_tokens = 100
    result.llm_calls[0].completion_tokens = 50
    result.llm_calls[0].cost_usd = Decimal("0.001")
    assert not check_cost_total(result).passed


def test_verify_job_passes_on_a_good_job():
    verification = verify_job(_job(), 1200, 100)
    assert verification.passed, [c.detail for c in verification.checks]


def test_verify_job_fails_without_a_result():
    job = _job()
    job["result"] = None
    assert not verify_job(job, 1200, 100).passed


def test_latency_tracker_stats():
    tracker = LatencyTracker()
    for s in (0.01, 0.02, 0.03):
        tracker.record("transcribe", s)
    summary = tracker.summary()["transcribe"]
    assert summary["n"] == 3
    assert summary["mean_ms"] == 20.0
    assert summary["p50_ms"] == 20.0
