"""Measure the baseline and the current pipeline on the 55 cases.

Baseline = the v0.1.0 behavior: verification off, every job that
finishes is marked done. Current = the Phase 3 pipeline: the verdict
routes the job to done, review, or failed. An "escape" is a case
marked done whose expected verdict is not auto_approve. A "match"
is a job whose status is the verdict's status (done = auto_approve,
review = review, failed = reject).

Usage: python evals/run_cases.py — writes evals/baseline.json.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from evals.case_tools import effective_status, run_case

CASES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cases")


STATUS_FOR_VERDICT = {
    "auto_approve": "done",
    "review": "review",
    "reject": "failed",
}


def measure():
    """Run every case twice; return (summary, rows)."""
    with open(os.path.join(CASES_DIR, "_manifest.json")) as f:
        manifest = json.load(f)
    rows = []
    summary = {
        "total": 0,
        "baseline_escapes": 0,
        "phase3_matches": 0,
        "phase3_escapes": 0,
        "phase3_mismatches": [],
    }
    for entry in manifest["cases"]:
        with open(os.path.join(CASES_DIR, f"{entry['case_id']}.json")) as f:
            case = json.load(f)
        expected = entry["expected_verdict"]
        baseline = run_case(case, verify_on=False)
        phase3 = run_case(case, verify_on=True)
        baseline_status = effective_status(baseline, case, verify=False)
        phase3_status = effective_status(phase3, case, verify=True)
        baseline_done = baseline_status == "done"
        tamper_caught = bool(case.get("tamper")) and phase3_status == "review"
        escaped_baseline = baseline_done and expected != "auto_approve"
        escaped_phase3 = phase3_status == "done" and expected != "auto_approve"
        matched = phase3_status == STATUS_FOR_VERDICT[expected]
        rows.append(
            {
                "case_id": entry["case_id"],
                "archetype": entry["archetype"],
                "expected": expected,
                "baseline": baseline_status,
                "phase3": phase3_status,
                "escaped_baseline": escaped_baseline,
                "escaped_phase3": escaped_phase3,
                "matched": matched,
                "tamper_caught": tamper_caught,
            }
        )
        summary["total"] += 1
        summary["baseline_escapes"] += escaped_baseline
        summary["phase3_matches"] += matched
        summary["phase3_escapes"] += escaped_phase3
        if not matched:
            summary["phase3_mismatches"].append(entry["case_id"])
    return summary, rows


def main():
    summary, rows = measure()
    out = {"summary": summary, "rows": rows}
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "baseline.json"), "w") as f:
        json.dump(out, f, indent=2, sort_keys=True)
        f.write("\n")
    print(f"total: {summary['total']}")
    print(
        f"baseline escapes: {summary['baseline_escapes']} "
        f"({summary['baseline_escapes'] / summary['total']:.0%} of cases)"
    )
    print(f"Phase 3 matches: {summary['phase3_matches']}/{summary['total']}")
    print(f"Phase 3 escapes: {summary['phase3_escapes']}")
    if summary["phase3_mismatches"]:
        print(f"Phase 3 mismatches: {summary['phase3_mismatches']}")
    print("\nPhase 3 escapes by archetype:")
    from collections import Counter

    esc = Counter(r["archetype"] for r in rows if r["escaped_phase3"])
    for archetype, n in sorted(esc.items()):
        print(f"  {archetype}: {n}")


if __name__ == "__main__":
    main()
