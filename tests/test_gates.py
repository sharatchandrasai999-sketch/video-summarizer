"""Phase 3: each gate passes a good job and fails one bad job."""

from src.gates import run_gates
from src.schemas import JobResult

TRANSCRIPT = (
    "Preheat the oven to 180 degrees. Chop the onions finely and set "
    "them aside. Heat oil in a large pan over medium heat."
)
SEGMENTS = [
    {"start": 0.0, "end": 5.0, "text": "Preheat the oven to 180 degrees."},
    {"start": 5.0, "end": 10.0, "text": "Chop the onions finely and set them aside."},
    {"start": 10.0, "end": 15.0, "text": "Heat oil in a large pan over medium heat."},
]
CHUNK_TEXT = (
    "Preheat the oven to 180 degrees. Chop the onions finely and set "
    "them aside. Heat oil in a large pan over medium heat."
)
CALL = {
    "backend": "groq",
    "model": "openai/gpt-oss-120b",
    "prompt_tokens": 1200,
    "completion_tokens": 300,
    "cost_usd": "0",
    "duration_s": 0.0,
}


def _result(**overrides):
    base = {
        "summary": "Preheat the oven. Chop the onions finely.",
        "key_points": ["Chop the onions finely", "Heat oil in a pan"],
        "chapters": [{"title": "Intro", "start": 0.0}],
        "transcript": TRANSCRIPT,
        "segments": SEGMENTS,
        "chunks": [{"text": CHUNK_TEXT, "start": 0.0, "end": 15.0, "words": 23}],
        "strategy": "map_reduce",
        "llm_calls": [dict(CALL)],
        "total_cost_usd": "0",
    }
    base.update(overrides)
    return JobResult.model_validate(base)


def _failed_names(result, max_words=1200):
    return {g.name for g in run_gates(result, max_words) if not g.passed}


def test_all_gates_pass_on_a_good_job():
    assert _failed_names(_result()) == set()


def test_empty_summary_fails_one_gate():
    assert _failed_names(_result(summary="")) == {"summary_present"}


def test_no_key_points_fails_one_gate():
    assert _failed_names(_result(key_points=[])) == {"key_points"}


def test_duplicate_key_points_fails_one_gate():
    result = _result(key_points=["Chop the onions finely", "Chop the onions finely"])
    assert _failed_names(result) == {"key_points"}


def test_ungrounded_point_fails_grounding():
    result = _result(key_points=["Chop the onions finely", "The CEO announced a merger"])
    assert _failed_names(result) == {"grounding"}


def test_copy_fails_not_a_copy():
    long_transcript = " ".join([TRANSCRIPT] * 3)
    result = _result(
        summary=long_transcript,
        transcript=long_transcript,
        segments=[
            {"start": 0.0, "end": 5.0, "text": TRANSCRIPT},
            {"start": 5.0, "end": 10.0, "text": TRANSCRIPT},
            {"start": 10.0, "end": 15.0, "text": TRANSCRIPT},
        ],
    )
    assert _failed_names(result) == {"not_a_copy"}


def test_chunk_over_limit_fails_one_gate():
    result = _result(chunks=[{"text": "word " * 1300, "start": 0.0, "end": 15.0, "words": 1300}])
    assert _failed_names(result) == {"chunks_within_limit"}


def test_chapter_out_of_range_fails_one_gate():
    result = _result(chapters=[{"title": "Outro", "start": 9999.0}])
    assert _failed_names(result) == {"chapters_in_range"}


def test_unverifiable_cost_fails_one_gate():
    result = _result(
        llm_calls=[dict(CALL, model="llama-4-scout-17b-16e-instruct", cost_usd=None)],
        total_cost_usd=None,
    )
    assert _failed_names(result) == {"cost_verifiable"}


def test_over_budget_fails_one_gate():
    result = _result(
        llm_calls=[
            dict(
                CALL,
                model="llama-3.3-70b-versatile",
                prompt_tokens=100000,
                completion_tokens=20000,
                cost_usd="0.0748",
            )
        ],
        total_cost_usd="0.0748",
    )
    assert _failed_names(result) == {"budget"}
