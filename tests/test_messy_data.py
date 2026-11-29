"""Phase 2: the messy data is deterministic and the labels re-derive."""

import filecmp
import json
import os

from evals.case_tools import run_case
from evals.run_cases import measure
from scripts.generate_messy_data import main as generate

CASES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "evals", "cases"
)


def _load(case_id):
    with open(os.path.join(CASES_DIR, f"{case_id}.json")) as f:
        return json.load(f)


def test_generator_is_deterministic(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    generate(str(a))
    generate(str(b))
    names_a = sorted(os.listdir(a))
    names_b = sorted(os.listdir(b))
    assert names_a == names_b
    assert len(names_a) == 56  # 55 cases + manifest
    for name in names_a:
        assert filecmp.cmp(os.path.join(a, name), os.path.join(b, name), shallow=False), (
            f"{name} differs between runs"
        )


def test_manifest_counts():
    with open(os.path.join(CASES_DIR, "_manifest.json")) as f:
        manifest = json.load(f)
    assert manifest["total"] == 55
    assert manifest["seed"] == 42
    assert manifest["verdict_counts"] == {"auto_approve": 10, "reject": 8, "review": 37}


def test_cross_check_rederives_every_label():
    """Re-run every case and re-derive its verdict: 0 mismatches."""
    with open(os.path.join(CASES_DIR, "_manifest.json")) as f:
        manifest = json.load(f)
    from src.policy import verdict_for_job

    mismatches = []
    for entry in manifest["cases"]:
        case = _load(entry["case_id"])
        job = run_case(case, verify_on=False)
        if job["status"] == "failed":
            verdict = "reject"
        else:
            verdict, _ = verdict_for_job(job, case["max_chunk_words"], case["chunk_overlap_words"])
        if verdict != entry["expected_verdict"]:
            mismatches.append(
                f"{entry['case_id']}: manifest {entry['expected_verdict']}, re-derived {verdict}"
            )
    assert not mismatches, mismatches


def test_baseline_numbers():
    summary, _rows = measure()
    assert summary == {
        "total": 55,
        "baseline_escapes": 39,
        "phase3_matches": 55,
        "phase3_escapes": 0,
        "phase3_mismatches": [],
    }
