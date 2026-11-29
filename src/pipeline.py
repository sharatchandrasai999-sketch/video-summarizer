"""The full pipeline: video -> audio -> transcript -> chunks -> summary.

Steps update the job record so the API can report progress. The transcribe
and summarize steps accept injected functions so tests can run without
models or a GPU.

Phase 1: each stage is timed, the finished result is typed and
verified before the job is marked done, and a verification failure
fails the job with the reason instead of shipping a bad summary.

Phase 3: the verdict decides where the job lands. The policy runs
the gates and the verification; the pipeline only routes on the
answer — auto_approve goes to done, review goes to review, and a
reject fails the job. Nothing ships on a failed gate.
"""

import os
from decimal import Decimal

from src.audio import extract_audio
from src.chunking import chunk_segments
from src.gates import DAILY_LIMIT_USD
from src.policy import verdict_for_job
from src.prod_config import prod_settings
from src.schemas import JobResult
from src.store import queue_review, save_job, would_exceed_daily_budget
from src.summarize import make_client, summarize
from src.telemetry import LatencyTracker, StageTimer, log
from src.transcribe import transcribe_audio


def _store_result(result: JobResult) -> dict:
    """JobResult as a JSON-safe dict: Decimals become strings."""
    d = result.model_dump()
    d["total_cost_usd"] = str(d["total_cost_usd"]) if d["total_cost_usd"] is not None else None
    for call in d["llm_calls"]:
        call["cost_usd"] = str(call["cost_usd"]) if call["cost_usd"] is not None else None
    return d


def _record(
    job_id: str,
    status: str,
    result: dict | None = None,
    reasons: list[str] | None = None,
    error: str | None = None,
) -> None:
    """Best-effort: the JSON job file is the source of truth; the
    SQLite store is an index for the review queue and dashboard.
    A store failure must not fail a job."""
    try:
        save_job(prod_settings.database_path, job_id, status, result, error)
        if status == "review":
            queue_review(prod_settings.database_path, job_id, reasons or [])
    except Exception as exc:  # noqa: BLE001 - the job already finished
        log.warning("store.record_failed", job_id=job_id, error=str(exc))


def run_job(
    job_id: str,
    video_path: str,
    store,
    settings,
    transcribe_fn=None,
    summarize_fn=None,
    llm_client=None,
):
    """llm_client: use this client instead of make_client(settings).
    The eval runner injects a fake client with canned responses."""
    tracker = LatencyTracker()
    try:
        store.update(job_id, status="extracting", progress=5)
        audio_path = os.path.join(settings.job_dir, job_id, "audio.wav")
        os.makedirs(os.path.dirname(audio_path), exist_ok=True)
        with StageTimer(tracker, "extract"):
            extract_audio(video_path, audio_path)

        store.update(job_id, status="transcribing", progress=25)
        transcribe = transcribe_fn or transcribe_audio
        with StageTimer(tracker, "transcribe"):
            segments = transcribe(
                audio_path,
                model_name=settings.whisper_model,
                device=settings.whisper_device,
                compute_type=settings.whisper_compute,
            )
        if not segments:
            raise RuntimeError("No speech found in the audio.")

        store.update(job_id, status="summarizing", progress=60)
        with StageTimer(tracker, "chunk"):
            chunks = chunk_segments(
                segments,
                max_words=settings.max_chunk_words,
                overlap_words=settings.chunk_overlap_words,
            )
        if summarize_fn is not None:
            result = summarize_fn(chunks)
            calls = []
        else:
            client = llm_client if llm_client is not None else make_client(settings)
            with StageTimer(tracker, "summarize"):
                result = summarize(chunks, settings.strategy, client)
            calls = [c.model_dump() for c in client.calls]

        known_costs = [c["cost_usd"] for c in calls if c["cost_usd"] is not None]
        total_cost = sum(known_costs, Decimal(0)) if len(known_costs) == len(calls) else None
        typed = JobResult(
            summary=result.get("summary", ""),
            key_points=result.get("key_points", []),
            chapters=result.get("chapters", []),
            transcript=" ".join(s["text"] for s in segments),
            segments=segments,
            chunks=chunks,
            strategy=settings.strategy,
            llm_calls=calls,
            total_cost_usd=total_cost,
        )
        stored = _store_result(typed)

        if prod_settings.verify_on_complete:
            job = store.get(job_id)
            job["result"] = stored
            verdict, reasons = verdict_for_job(
                job, settings.max_chunk_words, settings.chunk_overlap_words
            )
            log.info(
                "job.verdict",
                job_id=job_id,
                verdict=verdict,
                reasons=reasons,
            )
            if reasons:
                typed.gate_reasons = reasons
                stored = _store_result(typed)
            if verdict == "reject":
                raise RuntimeError(f"rejected: {'; '.join(reasons)}")
            if verdict == "review":
                log.info("job.review", job_id=job_id, reasons=reasons)
                store.update(job_id, status="review", progress=100, result=stored)
                _record(job_id, "review", stored, reasons)
                return
            if verdict == "auto_approve" and typed.total_cost_usd is not None:
                # The daily budget is enforced here, not in the gates:
                # only the store can add up a day's spend.
                try:
                    over_daily = would_exceed_daily_budget(
                        typed.total_cost_usd, prod_settings.database_path
                    )
                except Exception as exc:  # noqa: BLE001 - store unreadable
                    log.warning("store.budget_check_failed", job_id=job_id, error=str(exc))
                    over_daily = False
                if over_daily:
                    reasons = [f"daily budget ${DAILY_LIMIT_USD} would be exceeded"]
                    typed.gate_reasons = reasons
                    stored = _store_result(typed)
                    log.info("job.review", job_id=job_id, reasons=reasons)
                    store.update(job_id, status="review", progress=100, result=stored)
                    _record(job_id, "review", stored, reasons)
                    return

        log.info("job.done", job_id=job_id, latency_ms=tracker.summary())
        store.update(job_id, status="done", progress=100, result=stored)
        _record(job_id, "done", stored)
    except Exception as exc:  # noqa: BLE001 - surfaced to the API as job error
        log.info("job.failed", job_id=job_id, error=str(exc))
        store.update(job_id, status="failed", error=str(exc))
        _record(job_id, "failed", error=str(exc))
