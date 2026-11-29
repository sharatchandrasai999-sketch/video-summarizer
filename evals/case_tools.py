"""Run one eval case through the real pipeline and measure it.

Shared by the generator (which computes the ground truth) and the
runner (which measures the baseline and the Phase 1 pipeline). The
audio extraction is faked — cases carry segments, not video files —
and the LLM is the case's FakeClient. Everything else is the real
code: chunker, strategies, typed result, verification.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import Settings
from evals.fake_client import FakeClient
from src import pipeline as pipeline_module
from src.jobs import JobStore
from src.pipeline import run_job
from src.prod_config import prod_settings


def _fake_extract(video_path, out_path):
    with open(out_path, "wb") as f:
        f.write(b"fake-audio")
    return out_path


def run_case(case: dict, verify_on: bool) -> dict:
    """Run the case; return the finished (or failed) job dict."""
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(
            upload_dir=os.path.join(tmp, "uploads"),
            job_dir=os.path.join(tmp, "jobs"),
            llm_backend="mock",
            strategy=case["strategy"],
            max_chunk_words=case.get("max_chunk_words", 1200),
            chunk_overlap_words=case.get("chunk_overlap_words", 100),
        )
        store = JobStore(settings.job_dir)
        job_id = store.create(case.get("filename", "clip.mp4"), case["strategy"])
        old_verify = prod_settings.verify_on_complete
        old_extract = pipeline_module.extract_audio
        old_db = prod_settings.database_path
        pipeline_module.extract_audio = _fake_extract
        prod_settings.verify_on_complete = verify_on
        # The pipeline records finished jobs in the SQLite store; a
        # case run gets a throwaway database, not the real one.
        prod_settings.database_path = os.path.join(tmp, "videosum.db")
        try:
            client = FakeClient(case["llm_responses"], case.get("llm_calls_meta", []))
            run_job(
                job_id,
                os.path.join(tmp, "clip.mp4"),
                store,
                settings,
                transcribe_fn=lambda audio_path, **kw: case["segments"],
                llm_client=client,
            )
        finally:
            pipeline_module.extract_audio = old_extract
            prod_settings.verify_on_complete = old_verify
            prod_settings.database_path = old_db
        job = store.get(job_id)
    if case.get("tamper"):
        apply_tamper(job, case["tamper"])
    return job


def effective_status(job: dict, case: dict, verify: bool) -> str:
    """The status the job ends up with, once the record is checked.

    A tamper corrupts the record after the pipeline finished, so the
    pipeline's own verification never sees it. When the record is
    checked (verify=True), re-running verification catches it and the
    job lands in review. When nothing checks it (the baseline), the
    tampered record ships as done.
    """
    status = job["status"]
    if verify and case.get("tamper") and status == "done":
        from src.verification import verify_job

        tampered = verify_job(job, case["max_chunk_words"], case["chunk_overlap_words"])
        if not tampered.passed:
            return "review"
    return status


def apply_tamper(job: dict, tamper: str) -> None:
    """Mutate a finished job the way a bad actor (or a bug) would."""
    if tamper == "chunk_words":
        # the chunk claims one more word than its text has
        job["result"]["chunks"][0]["words"] += 1
    elif tamper == "cost":
        # the recorded call cost no longer matches the price table;
        # the total is bumped too, so only the recompute catches it
        job["result"]["llm_calls"][0]["cost_usd"] = "0.50"
        job["result"]["total_cost_usd"] = "0.50"
    elif tamper == "audit":
        # a forged jump straight from queued to done
        job["audit"] = [job["audit"][0], "queued -> done"]
    else:
        raise ValueError(f"unknown tamper {tamper!r}")
