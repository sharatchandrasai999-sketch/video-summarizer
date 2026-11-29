"""Run the benchmark and write docs/BENCHMARK.json + docs/BENCHMARK.md."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from evals.benchmark import run_benchmark

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _spend(result, archetype):
    from decimal import Decimal

    total = Decimal(0)
    for row in result["rows"]:
        if (
            row["archetype"] == archetype
            and row["baseline"] == "done"
            and row["baseline_cost"] is not None
        ):
            total += Decimal(row["baseline_cost"])
    return total.normalize()


def _md(result):
    b, o = result["baseline"], result["optimised"]
    over_budget = _spend(result, "over_budget")
    stale = _spend(result, "stale_prices")
    lines = [
        "# Benchmark",
        "",
        (
            "Baseline (v0.1.0 behavior: verification off, every finished job "
            "ships) vs the optimised Phase 3 pipeline (verdict routing) on "
            f"the {result['total_cases']} messy cases. Latency is wall-clock "
            "per case for the fake pipeline run — both paths run the same "
            "fake client, so it measures pipeline overhead, not production "
            "latency; Whisper and a real LLM would dominate both."
        ),
        "",
        "| Metric | Baseline | Optimised |",
        "|---|---|---|",
        (
            f"| Accuracy | {b['correct']}/{result['total_cases']} "
            f"({b['accuracy']:.1%}) | {o['correct']}/{result['total_cases']} "
            f"({o['accuracy']:.1%}) |"
        ),
        f"| Errors escaped | {b['errors_escaped']} | {o['errors_escaped']} |",
        (
            f"| Auto-approve precision | {b['auto_approve_precision']:.1%} | "
            f"{o['auto_approve_precision']:.1%} |"
        ),
        f"| Approved spend | ${b['approved_spend_usd']} | ${o['approved_spend_usd']} |",
        (
            f"| Shipped at unverifiable cost | "
            f"{b['approved_spend_unverifiable_cases']} cases | "
            f"{o['approved_spend_unverifiable_cases']} cases |"
        ),
        (
            f"| Latency mean / p50 / p95 (ms) | {b['latency_ms']['mean']} / "
            f"{b['latency_ms']['p50']} / {b['latency_ms']['p95']} | "
            f"{o['latency_ms']['mean']} / {o['latency_ms']['p50']} / "
            f"{o['latency_ms']['p95']} |"
        ),
        "",
        (
            f"The baseline's ${b['approved_spend_usd']} approved spend is "
            f"${over_budget} of real over-budget work (4 cases on "
            "llama-3.3-70b-versatile at $0.59/$0.79 per 1M tokens) plus "
            f"${stale} of fabricated cost records (4 stale-price cases "
            "whose recorded $0.50 calls were really $0). The optimised "
            "path ships only the 10 clean cases, all on the free tier, "
            "so its approved spend is $0."
        ),
        "",
        (
            "See `docs/FAILURE_ANALYSIS.md` for where the baseline goes "
            "wrong and the honest limits of the optimised path."
        ),
        "",
    ]
    return "\n".join(lines)


def main():
    result = run_benchmark()
    # JSON cannot hold Decimals; costs are already strings, latencies
    # are floats, so the result is JSON-safe as built.
    with open(os.path.join(ROOT, "docs", "BENCHMARK.json"), "w") as f:
        json.dump(result, f, indent=2, sort_keys=True)
        f.write("\n")
    with open(os.path.join(ROOT, "docs", "BENCHMARK.md"), "w") as f:
        f.write(_md(result))
    b, o = result["baseline"], result["optimised"]
    print(
        f"baseline: {b['correct']}/{result['total_cases']} "
        f"({b['accuracy']:.1%}), {b['errors_escaped']} escapes, "
        f"${b['approved_spend_usd']} approved spend"
    )
    print(
        f"optimised: {o['correct']}/{result['total_cases']} "
        f"({o['accuracy']:.1%}), {o['errors_escaped']} escapes, "
        f"${o['approved_spend_usd']} approved spend"
    )


if __name__ == "__main__":
    main()
