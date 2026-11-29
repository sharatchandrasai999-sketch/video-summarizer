# Data

## Job record (one JSON file per job in `jobs/`)

```json
{
  "job_id": "abc123def456",
  "filename": "clip.mp4",
  "strategy": "map_reduce",
  "status": "done",
  "progress": 100,
  "created_at": 1764370000.0,
  "error": null,
  "result": { "...": "see below" },
  "audit": [
    "abc123def456: QUEUED",
    "queued -> extracting",
    "extracting -> transcribing",
    "transcribing -> summarizing",
    "summarizing -> done"
  ]
}
```

Statuses: `queued -> extracting -> transcribing -> summarizing ->
done`, with `failed` reachable from any stage. `done` and `failed`
are terminal.

## Job result

- `summary`: string, non-empty.
- `key_points`: list of strings.
- `chapters`: list of `{"title": str, "start": float}` (map_reduce
  fallback) or `{"title": str, "part": int}` (reduce prompt output).
- `transcript`: the full segment text joined with spaces.
- `segments`: `[{"start", "end", "text"}]`, end >= start, non-empty
  text (Whisper drops empty segments).
- `chunks`: `[{"text", "start", "end", "words"}]` — whole segments
  only, never cut mid-sentence; `words` is the word count of `text`;
  chunks are ordered by start.
- `strategy`: stuff | map_reduce | refine.
- `llm_calls`: one record per LLM call: backend, model,
  prompt/completion tokens (null when the API did not report them),
  `cost_usd` (string Decimal, or null when unverifiable), duration.
- `total_cost_usd`: string Decimal, or null when any call is
  unverifiable.

## Cost table (`src/llm_cost.py`)

| Model | Backend | Price (USD per 1M in/out) |
|---|---|---|
| openai/gpt-oss-120b | groq | $0 / $0 (free tier) |
| any | mock | $0 by construction |
| any | vllm | $0 (self-hosted, no API bill) |
| anything else | any | unverifiable (None) |

Add a price only with its source. A made-up price is worse than an
honest "unknown".

## Chunking rules (the verification recomputes these)

Chunks are built from whole segments with a word overlap
(`MAX_CHUNK_WORDS` 1200, `CHUNK_OVERLAP_WORDS` 100 by default).
Re-running `chunk_segments` on the stored segments must reproduce
the stored chunks exactly.

## Messy eval data (Phase 2)

`scripts/generate_messy_data.py` (seed 42, byte-identical re-runs)
builds 55 cases in `evals/cases/` (`VS-001`–`VS-055` +
`_manifest.json`). Each case is a pipeline input (segments, canned
LLM responses, per-call metadata, an optional tamper) plus the
ground truth — `expected_verdict` + `reasons` — computed by the
real code: the case runs through the real pipeline with
verification off, and `policy.verdict_for_job` decides. The
generator never assigns a verdict itself.

| Archetype | n | Verdicts |
|---|---|---|
| clean | 10 | auto_approve 10 |
| empty_transcript | 4 | reject 4 |
| malformed | 5 | reject 4, review 1 |
| empty_summary | 4 | review 4 |
| ungrounded | 6 | review 6 |
| unknown_model | 5 | review 5 |
| stale_prices | 4 | review 4 |
| over_budget | 4 | review 4 |
| chunk_anomaly | 5 | review 5 |
| guard_evasion | 5 | review 5 |
| cost_missing_tokens | 3 | review 3 |
| **Total** | **55** | **auto_approve 10, reject 8, review 37** |

Verdict meanings: **reject** — no summary is possible (no speech,
malformed segments); **review** — the job finished but a human
should look (unverifiable or over-budget cost, ungrounded claims,
a summary that copies the transcript, chunks over the word limit,
chapters outside the transcript, empty or duplicate key points,
a failed verification); **auto_approve** — ships as-is. The
per-job budget is $0.05, the daily budget $1.00 (`src/policy.py`).

## Baseline measurement (Phase 2, `evals/run_cases.py`)

"Escape" = a case marked done whose expected verdict is not
auto_approve. `evals/baseline.json` holds every case's outcome.

| | Escapes | Notes |
|---|---|---|
| Baseline (verification off, v0.1.0 behavior) | **39 of 55 (71%)** | every review case ships, plus 2 empty-transcript rejects |
| Phase 1 (verification on) | **18 of 55** | ungrounded 6, over-budget 4, chunk anomalies 5, empty key points 2, summary-copy 1 |
| Phase 1 over-blocked | **19** | failed instead of review: cost lies 12, tampered records 4, empty summary 2, non-monotonic segments 1 |

Phase 1 points the right way on 37 of 55. The 18 escapes are all
semantic — verification recomputes math, it cannot judge meaning —
and the 19 over-blocks are the missing review state.

## Pipeline measurement (Phase 3, `evals/run_cases.py`)

The Phase 3 pipeline routes on the verdict: done, review, or
failed. It matches ground truth **55/55, 0 escapes** — the 18
Phase 1 escapes and the 19 over-blocks are all gone. The baseline
still escapes 39 of 55 (71%), so the improvement is the gates,
not the data.

One measurement caveat: a tamper corrupts the record after the
pipeline finished, so the pipeline's own verification never sees
it. The runner re-runs verification on the tampered record to
check it is caught — all 8 tamper cases are.

## Benchmark (Phase 4, `docs/BENCHMARK.md` + `docs/BENCHMARK.json`)

| Metric | Baseline | Optimised |
|---|---|---|
| Accuracy | 16/55 (29.1%) | 55/55 (100%) |
| Errors escaped | 39 | 0 |
| Auto-approve precision | 20.4% | 100% |
| Approved spend | $2.4488 | $0 |
| Shipped at unverifiable cost | 8 cases | 0 cases |
| Latency mean / p50 / p95 (ms) | ~1.4 / ~1.3 / ~1.8 | ~2.1 / ~1.5 / ~2.5 |

The baseline's approved spend is $0.4488 of real over-budget work
plus $2.00 of fabricated cost records. Latency is wall-clock per
case for the fake pipeline run — pipeline overhead, not production
latency; the gates add about 0.7 ms per case. See
`docs/FAILURE_ANALYSIS.md` for the escape breakdown and the
honest limits.

## Store and review queue (Phase 5)

Every finished job is recorded in `data/videosum.db` (jobs and
review_items tables). Review jobs are queued with their gate
reasons; a human approves (ships) or rejects (fails) them on the
dashboard or the API. The daily $1.00 budget is enforced at
completion from the store's record of today's done jobs. The
benchmark numbers are unchanged: the store adds no new gates.

Known limits of this data: grounding is word overlap, so a
paraphrase with new words reads as ungrounded; the fake client
stands in for real LLM output; non-monotonic segments are caught
only by the segment-order check, and the chunker itself trusts
segment order.
