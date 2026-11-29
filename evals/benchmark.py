"""Benchmark: baseline vs optimised on the 55 messy cases (Phase 4).

Definitions, so the numbers mean the same thing every run:

- accuracy: the job's status is the verdict's status (done =
  auto_approve, review = review, failed = reject). The baseline has
  no review state, so a review case can never match for it.
- errors escaped: a case marked done whose expected verdict is not
  auto_approve.
- auto-approve precision: of the cases marked done, the fraction
  that are actually auto_approve.
- approved spend: the recorded LLM cost of the cases marked done.
  A done case whose cost is None (unknown model, missing tokens)
  is counted separately as shipped at unverifiable cost.
- latency: wall-clock per case for the whole fake pipeline run.
  Both paths run the same fake client, so this measures pipeline
  overhead, not production latency — Whisper and a real LLM would
  dominate both.

A tamper corrupts the record after the pipeline finished, so the
pipeline's own verification never sees it; see
case_tools.effective_status for how that is scored.
"""

import json
import os
import statistics
import sys
import time
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from evals.case_tools import effective_status, run_case

CASES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cases")
STATUS_FOR_VERDICT = {
    "auto_approve": "done",
    "review": "review",
    "reject": "failed",
}


def _cost(job):
    """The job's recorded total cost as a string, or None.

    Strings, because the benchmark result is written to JSON and
    JSON cannot hold Decimals.
    """
    result = job.get("result") or {}
    total = result.get("total_cost_usd")
    return total if total is not None else None


def _summarise(rows, key):
    """Accuracy, escapes, precision, spend, latency for one path."""
    done = [r for r in rows if r[key] == "done"]
    correct = sum(1 for r in rows if r[key] == STATUS_FOR_VERDICT[r["expected"]])
    escaped = sum(1 for r in done if r["expected"] != "auto_approve")
    approved = [r for r in done if r[f"{key}_cost"] is not None]
    unverifiable = [r for r in done if r[f"{key}_cost"] is None]
    spend = sum((Decimal(r[f"{key}_cost"]) for r in approved), Decimal(0))
    latencies = sorted(r[f"{key}_latency_ms"] for r in rows)
    return {
        "accuracy": correct / len(rows),
        "correct": correct,
        "errors_escaped": escaped,
        "auto_approve_precision": len([r for r in done if r["expected"] == "auto_approve"])
        / len(done)
        if done
        else 0.0,
        "approved_spend_usd": str(spend.normalize()),
        "approved_spend_unverifiable_cases": len(unverifiable),
        "latency_ms": {
            "mean": round(statistics.mean(latencies), 3),
            "p50": round(statistics.median(latencies), 3),
            "p95": round(latencies[int(0.95 * len(latencies)) - 1], 3),
        },
    }


def run_benchmark():
    with open(os.path.join(CASES_DIR, "_manifest.json")) as f:
        manifest = json.load(f)
    rows = []
    for entry in manifest["cases"]:
        with open(os.path.join(CASES_DIR, f"{entry['case_id']}.json")) as f:
            case = json.load(f)
        expected = entry["expected_verdict"]
        t0 = time.perf_counter()
        baseline_job = run_case(case, verify_on=False)
        baseline_ms = (time.perf_counter() - t0) * 1000
        t0 = time.perf_counter()
        optimised_job = run_case(case, verify_on=True)
        optimised_ms = (time.perf_counter() - t0) * 1000
        baseline_status = effective_status(baseline_job, case, verify=False)
        optimised_status = effective_status(optimised_job, case, verify=True)
        rows.append(
            {
                "case_id": entry["case_id"],
                "archetype": entry["archetype"],
                "expected": expected,
                "baseline": baseline_status,
                "optimised": optimised_status,
                "baseline_cost": _cost(baseline_job),
                "optimised_cost": _cost(optimised_job),
                "baseline_latency_ms": round(baseline_ms, 3),
                "optimised_latency_ms": round(optimised_ms, 3),
            }
        )
    return {
        "total_cases": len(rows),
        "baseline": _summarise(rows, "baseline"),
        "optimised": _summarise(rows, "optimised"),
        "rows": rows,
    }
