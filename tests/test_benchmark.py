"""Phase 4: the benchmark numbers are what the runs say they are."""

from collections import Counter

from evals.benchmark import run_benchmark


def test_benchmark_numbers():
    result = run_benchmark()
    assert result["total_cases"] == 55
    baseline = result["baseline"]
    optimised = result["optimised"]
    assert baseline["correct"] == 16
    assert baseline["errors_escaped"] == 39
    assert baseline["approved_spend_usd"] == "2.4488"
    assert baseline["approved_spend_unverifiable_cases"] == 8
    assert optimised["correct"] == 55
    assert optimised["errors_escaped"] == 0
    assert optimised["approved_spend_usd"] == "0"
    assert optimised["approved_spend_unverifiable_cases"] == 0


def test_benchmark_escapes_by_archetype():
    result = run_benchmark()
    escapes = Counter(
        row["archetype"]
        for row in result["rows"]
        if row["baseline"] == "done" and row["expected"] != "auto_approve"
    )
    assert escapes == {
        "ungrounded": 6,
        "guard_evasion": 5,
        "unknown_model": 5,
        "chunk_anomaly": 5,
        "empty_summary": 4,
        "stale_prices": 4,
        "over_budget": 4,
        "cost_missing_tokens": 3,
        "empty_transcript": 2,
        "malformed": 1,
    }


def test_optimised_ships_only_the_clean_cases():
    result = run_benchmark()
    done = [row["case_id"] for row in result["rows"] if row["optimised"] == "done"]
    assert done == [f"VS-{i:03d}" for i in range(1, 11)]
