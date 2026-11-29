"""Phase 2: the verdict policy fires one rule at a time."""

from decimal import Decimal

from src.policy import verdict_for_job


def _job(**overrides):
    result = {
        "summary": "Preheat the oven. Chop the onions finely.",
        "key_points": ["Chop the onions finely", "Heat oil in a pan"],
        "chapters": [{"title": "Intro", "start": 0.0}],
        "transcript": (
            "Preheat the oven to 180 degrees. Chop the onions finely "
            "and set them aside. Heat oil in a large pan over medium heat."
        ),
        "segments": [
            {"start": 0.0, "end": 5.0, "text": "Preheat the oven to 180 degrees."},
            {"start": 5.0, "end": 10.0, "text": "Chop the onions finely and set them aside."},
            {"start": 10.0, "end": 15.0, "text": "Heat oil in a large pan over medium heat."},
        ],
        "chunks": [
            {
                "text": (
                    "Preheat the oven to 180 degrees. Chop the onions "
                    "finely and set them aside. Heat oil in a large pan "
                    "over medium heat."
                ),
                "start": 0.0,
                "end": 15.0,
                "words": 23,
            }
        ],
        "strategy": "map_reduce",
        "llm_calls": [
            {
                "backend": "groq",
                "model": "openai/gpt-oss-120b",
                "prompt_tokens": 1200,
                "completion_tokens": 300,
                "cost_usd": "0",
                "duration_s": 0.0,
            }
        ],
        "total_cost_usd": "0",
    }
    result.update(overrides)
    return {
        "job_id": "abc123",
        "filename": "clip.mp4",
        "strategy": "map_reduce",
        "status": "done",
        "progress": 100,
        "created_at": 0.0,
        "error": None,
        "result": result,
        "audit": [
            "abc123: QUEUED",
            "queued -> extracting",
            "extracting -> transcribing",
            "transcribing -> summarizing",
            "summarizing -> done",
        ],
    }


def test_clean_job_auto_approves():
    verdict, reasons = verdict_for_job(_job(), 1200, 100)
    assert verdict == "auto_approve", reasons


def test_empty_transcript_rejects():
    job = _job(segments=[], transcript="", chunks=[])
    verdict, reasons = verdict_for_job(job, 1200, 100)
    assert verdict == "reject"
    assert "no speech" in reasons[0]


def test_no_result_rejects():
    job = _job()
    job["result"] = None
    assert verdict_for_job(job, 1200, 100)[0] == "reject"


def test_invalid_record_rejects():
    job = _job()
    job["result"]["segments"] = [{"start": 10.0, "end": 5.0, "text": "x"}]
    assert verdict_for_job(job, 1200, 100)[0] == "reject"


def test_ungrounded_point_reviews():
    job = _job(key_points=["Chop the onions finely", "The CEO announced a merger in Q3"])
    verdict, reasons = verdict_for_job(job, 1200, 100)
    assert verdict == "review"
    assert any("ungrounded" in r for r in reasons)


def test_over_budget_reviews():
    job = _job(
        llm_calls=[
            {
                "backend": "groq",
                "model": "llama-3.3-70b-versatile",
                "prompt_tokens": 100000,
                "completion_tokens": 20000,
                "cost_usd": "0.0748",
                "duration_s": 0.0,
            }
        ],
        total_cost_usd="0.0748",
    )
    verdict, reasons = verdict_for_job(job, 1200, 100)
    assert verdict == "review"
    assert any("budget" in r for r in reasons)


def test_unverifiable_cost_reviews():
    job = _job(
        llm_calls=[
            {
                "backend": "groq",
                "model": "llama-4-scout-17b-16e-instruct",
                "prompt_tokens": 1000,
                "completion_tokens": 500,
                "cost_usd": None,
                "duration_s": 0.0,
            }
        ],
        total_cost_usd=None,
    )
    verdict, reasons = verdict_for_job(job, 1200, 100)
    assert verdict == "review"
    assert any("cannot be verified" in r for r in reasons)


def test_empty_key_points_reviews():
    job = _job(key_points=[])
    assert verdict_for_job(job, 1200, 100)[0] == "review"


def test_duplicate_key_points_reviews():
    job = _job(key_points=["Chop the onions finely", "Chop the onions finely"])
    assert verdict_for_job(job, 1200, 100)[0] == "review"


def test_chapter_outside_transcript_reviews():
    job = _job(chapters=[{"title": "Outro", "start": 9999.0}])
    verdict, reasons = verdict_for_job(job, 1200, 100)
    assert verdict == "review"
    assert any("outside" in r for r in reasons)


def test_chunk_over_max_words_reviews():
    job = _job(chunks=[{"text": "word " * 1300, "start": 0.0, "end": 15.0, "words": 1300}])
    # the recompute check also fails (the chunker would split this),
    # so the verdict is review either way
    assert verdict_for_job(job, 1200, 100)[0] == "review"


def test_llama_cost_math():
    from src.llm_cost import cost_for_call

    assert cost_for_call("groq", "llama-3.3-70b-versatile", 100000, 20000) == Decimal("0.0748")
