# Architecture

Video Summarizer v0.1.0: upload a video, Whisper transcribes it,
an LLM summarizes the transcript. Flask API, one JSON file per job.

```
POST /api/jobs            upload -> 202 {"job_id", "status": "queued"}
GET  /api/jobs/<id>       status + progress (no result payload)
GET  /api/jobs/<id>/result the summary, when done (409 before that)
GET  /healthz             {"ok": true} — unchanged since v0.1.0
GET  /health              richer: service, version, llm_backend, llm_model
GET  /                    tiny upload page
```

## Pipeline

```
video -> ffmpeg (16kHz mono wav) -> faster-whisper segments
      -> chunk_segments (whole segments, word overlap)
      -> summarize (stuff | map_reduce | refine) -> job result
```

Jobs run in background threads; the job record reports progress.
`run_job` accepts injected `transcribe_fn` / `summarize_fn` so tests
run without models or a GPU.

## Phase 1 — production layer (additive, v0.1.0 behavior preserved)

```
schemas.py       Pydantic v2: Segment, Chunk, SummaryResult, JobRecord,
                 JobResult, LLMCall, VerificationResult. Money is Decimal;
                 costs are stored as strings in the JSON job files.
state_machine.py The job lifecycle as a machine: queued -> extracting ->
                 transcribing -> summarizing -> done, failed from any
                 stage, review from summarizing (Phase 3). Illegal
                 transitions raise InvalidTransitionError. The job
                 record carries an audit trail (first entry uppercase
                 "job-xxx: QUEUED", later entries lowercase).
llm_cost.py      Price table + cost math. The default model
                 (openai/gpt-oss-120b on Groq's free tier) is $0, the
                 mock is $0 by construction, a self-hosted vLLM server
                 has no per-token bill. Any other model is unverifiable
                 (None), never silently $0.
verification.py  Pure checks that recompute instead of trusting: chunks
                 recomputed from the segments with the real chunker,
                 chunk word counts and order, summary structure, cost
                 total recomputed from the calls, audit trail replayed
                 through the state machine. A failed check fails the job.
telemetry.py     structlog JSON logging + LatencyTracker (per-stage
                 mean/p50/p95).
prod_config.py   VIDEOSUM_ settings for the new layer (log level,
                 verify_on_complete).
```

The pipeline times each stage, records every LLM call (tokens, cost,
duration) on the client, builds a typed JobResult, and verifies it
before marking the job done. Verification failure fails the job with
the reason in the error field.

## Phase 3 — gates and verdict routing

```
gates.py         One function per gate: summary present, key points
                 present and unique, grounding, not a copy, chunks
                 within the word limit, chapters in range, cost
                 verifiable, within the per-job budget.
policy.py        Combines the gates and the verification into one
                 verdict: auto_approve, review, or reject. The
                 single source of truth for where a job lands.
```

The pipeline routes on the verdict: auto_approve goes to done,
review goes to review (with the reasons stored on the result as
`gate_reasons` and surfaced by the API as `review_reasons`), and a
reject fails the job. The mock client answers each strategy in its
own shape, built from the words in the prompt, so local runs with
the mock now complete as done. The pipeline matches ground truth
55/55 on the messy cases.

## Phase 5 — store, review queue, dashboard

```
store.py         SQLite at data/videosum.db (VIDEOSUM_DATABASE_PATH
                 overrides it). Tables jobs and review_items. Every
                 operation opens its own short-lived connection.
                 save_job upserts a job without resetting created_at,
                 so a job decided days later still counts its spend
                 on the day it ran. spend_today adds up done jobs'
                 costs; would_exceed_daily_budget enforces $1.00/day.
```

The pipeline records every finished job in the store (best
effort — a store failure logs a warning and never fails a job)
and queues review jobs with their reasons. A human decides on
the dashboard or the API: approve ships the job (review -> done),
reject fails it (review -> failed), and a second decision gets a
409. The daily budget is checked at completion, after the
verdict: a job that would push the day past $1.00 goes to review
instead of shipping.

```
GET  /api/jobs            list jobs from the store (?status=)
GET  /api/review          list review items (?status=)
POST /api/review/<id>/decide  {"decision": "approve"|"reject"}
GET  /dashboard           review queue + recent jobs, with buttons
```

`make serve` runs gunicorn on 127.0.0.1:8000.

## What is still open

- **The Windows 500 error.** Still open; it needs the PowerShell
  traceback from the Windows laptop to diagnose.
