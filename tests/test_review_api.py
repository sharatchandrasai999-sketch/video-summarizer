"""Phase 5: the review queue through the API, end to end."""

import io
import json

import pytest

from config import Settings
from evals.fake_client import FakeClient
from src import pipeline
from src.app import create_app
from src.prod_config import prod_settings


def _upload(client, filename="clip.mp4"):
    resp = client.post(
        "/api/jobs",
        data={
            "file": (io.BytesIO(b"fake-video"), filename),
            "strategy": "map_reduce",
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 202
    return resp.get_json()["job_id"]


@pytest.fixture
def review_client(tmp_path, monkeypatch):
    settings = Settings(
        upload_dir=str(tmp_path / "uploads"),
        job_dir=str(tmp_path / "jobs"),
        llm_backend="mock",
        strategy="map_reduce",
    )
    db_path = str(tmp_path / "videosum.db")
    monkeypatch.setattr(prod_settings, "database_path", db_path)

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
    app = create_app(settings=settings, sync_jobs=True, db_path=db_path)
    return app.test_client()


def test_review_flow_approve_ships_the_job(review_client):
    job_id = _upload(review_client)
    assert review_client.get(f"/api/jobs/{job_id}").get_json()["status"] == "review"
    items = review_client.get("/api/review").get_json()["items"]
    assert len(items) == 1
    assert any("ungrounded" in r for r in items[0]["reasons"])
    item_id = items[0]["id"]

    resp = review_client.post(f"/api/review/{item_id}/decide", json={"decision": "approve"})
    assert resp.status_code == 200
    assert resp.get_json()["decision"] == "approve"
    assert review_client.get(f"/api/jobs/{job_id}").get_json()["status"] == "done"
    result = review_client.get(f"/api/jobs/{job_id}/result")
    assert result.status_code == 200
    assert result.get_json()["summary"] == "Welcome to the demo video."

    again = review_client.post(f"/api/review/{item_id}/decide", json={"decision": "reject"})
    assert again.status_code == 409


def test_review_flow_reject_fails_the_job(review_client):
    job_id = _upload(review_client)
    item_id = review_client.get("/api/review").get_json()["items"][0]["id"]
    resp = review_client.post(f"/api/review/{item_id}/decide", json={"decision": "reject"})
    assert resp.status_code == 200
    assert review_client.get(f"/api/jobs/{job_id}").get_json()["status"] == "failed"


def test_review_endpoints_handle_bad_input(review_client):
    assert (
        review_client.post("/api/review/999/decide", json={"decision": "approve"}).status_code
        == 404
    )
    job_id = _upload(review_client)
    item_id = review_client.get("/api/review").get_json()["items"][0]["id"]
    bad = review_client.post(f"/api/review/{item_id}/decide", json={"decision": "maybe"})
    assert bad.status_code == 400
    assert review_client.get("/dashboard").status_code == 200
    jobs = review_client.get("/api/jobs").get_json()["jobs"]
    assert any(j["job_id"] == job_id and j["status"] == "review" for j in jobs)
