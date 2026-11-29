"""Phase 3: the pipeline routes on the verdict — done, review, failed."""

import json
import os

from evals.case_tools import run_case

CASES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "evals",
    "cases",
)


def _load(case_id):
    with open(os.path.join(CASES_DIR, f"{case_id}.json")) as f:
        return json.load(f)


def test_clean_case_finishes_done():
    job = run_case(_load("VS-001"), verify_on=True)
    assert job["status"] == "done"
    assert job["result"]["gate_reasons"] == []


def test_ungrounded_case_goes_to_review():
    job = run_case(_load("VS-024"), verify_on=True)
    assert job["status"] == "review"
    assert any("ungrounded" in r for r in job["result"]["gate_reasons"])


def test_unknown_model_case_goes_to_review():
    job = run_case(_load("VS-030"), verify_on=True)
    assert job["status"] == "review"
    assert any("cannot be verified" in r for r in job["result"]["gate_reasons"])


def test_over_budget_case_goes_to_review():
    job = run_case(_load("VS-039"), verify_on=True)
    assert job["status"] == "review"
    assert any("budget" in r for r in job["result"]["gate_reasons"])


def test_no_speech_case_still_fails():
    job = run_case(_load("VS-011"), verify_on=True)
    assert job["status"] == "failed"
    assert "No speech" in job["error"]


def test_malformed_case_still_fails():
    job = run_case(_load("VS-015"), verify_on=True)
    assert job["status"] == "failed"


def test_baseline_still_ships_the_ungrounded_case():
    job = run_case(_load("VS-024"), verify_on=False)
    assert job["status"] == "done"


def test_review_job_shows_its_reasons_through_the_api(monkeypatch):
    """Upload a job whose summary the model invents; the status
    endpoint must name the reason instead of hiding it."""
    import io

    from config import Settings
    from evals.fake_client import FakeClient
    from src import pipeline
    from src.app import create_app

    settings = Settings(
        upload_dir="/tmp/vs-review-test/uploads",
        job_dir="/tmp/vs-review-test/jobs",
        llm_backend="mock",
        strategy="map_reduce",
    )

    def fake_extract(video_path, out_path):
        with open(out_path, "wb") as f:
            f.write(b"fake-audio")
        return out_path

    def fake_transcribe(audio_path, **kwargs):
        return [
            {"start": 0.0, "end": 5.0, "text": "welcome to the demo video"},
            {"start": 5.0, "end": 10.0, "text": "today we learn about summarization"},
        ]

    def fake_client(settings):
        return FakeClient(
            [
                "- welcome to the demo video today we learn",
                json.dumps(
                    {
                        "summary": "Welcome to the demo video.",
                        "key_points": ["The CEO announced a merger in Q3"],
                        "chapters": [{"title": "Intro", "start": 0.0}],
                    }
                ),
            ],
            [
                {
                    "backend": "groq",
                    "model": "openai/gpt-oss-120b",
                    "prompt_tokens": 1200,
                    "completion_tokens": 300,
                }
            ]
            * 2,
        )

    monkeypatch.setattr(pipeline, "extract_audio", fake_extract)
    monkeypatch.setattr(pipeline, "transcribe_audio", fake_transcribe)
    monkeypatch.setattr(pipeline, "make_client", fake_client)
    app = create_app(settings=settings, sync_jobs=True)
    client = app.test_client()
    resp = client.post(
        "/api/jobs",
        data={
            "file": (io.BytesIO(b"fake-video"), "clip.mp4"),
            "strategy": "map_reduce",
        },
        content_type="multipart/form-data",
    )
    job_id = resp.get_json()["job_id"]
    status = client.get(f"/api/jobs/{job_id}").get_json()
    assert status["status"] == "review"
    assert any("ungrounded" in r for r in status["review_reasons"])
    result = client.get(f"/api/jobs/{job_id}/result")
    assert result.status_code == 409
    assert any("ungrounded" in r for r in result.get_json()["review_reasons"])
