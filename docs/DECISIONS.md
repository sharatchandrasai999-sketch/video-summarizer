# Decisions (ADRs)

## ADR-001 — Flask stays; no FastAPI rewrite

**Context.** The other rebuilds added a FastAPI skeleton. This app
is Flask, with a working upload page and gunicorn deployment.

**Decision.** Keep Flask. The production layer wraps the Flask app:
a richer `/health` endpoint next to the untouched `/healthz`, and
structlog request logging. No framework migration.

**Consequence.** One less rewrite to verify, and the Docker and AWS
setup keep working as-is.

## ADR-002 — Job files stay JSON; the state machine sits on top

**Context.** Jobs are one JSON file each in `jobs/`. That is the
persistence, and it survives restarts.

**Decision.** Keep the JSON files. `JobStore.update` now validates
every status change through the state machine and appends to an
audit trail on the record. Old job files without an `audit` key get
one on their next update (`setdefault`).

**Consequence.** The store's shape changes by one field. Nothing
else about persistence changes in Phase 1.

## ADR-003 — Unknown model prices are unverifiable, never $0

**Context.** Only the free default (gpt-oss-120b on Groq), the mock,
and self-hosted vLLM have known costs ($0). Any other model has a
real price that is not in the table.

**Decision.** `cost_for_call` returns None for an unknown model or
a call without token counts. Verification fails the job with a
message naming the model and telling the user to add its price to
`src/llm_cost.py`. A missing price is a loud failure, not a free
pass.

**Consequence.** A user who points the app at a paid model without
recording its price gets a failed job, not a wrong $0.00 bill.

## ADR-004 — Verification recomputes with the real code

**Context.** A check that trusts the stored value checks nothing.

**Decision.** Chunk verification re-runs `chunk_segments` on the
stored segments and demands an exact match. Cost verification
re-runs `cost_for_call` on every recorded call. The audit check
replays the trail through the state machine.

**Consequence.** Verification catches a corrupted chunk list, a
tampered cost, and a forged audit trail. It cannot catch a wrong
transcript — Whisper's output is the ground truth here.

## ADR-005 — A failed verification fails the job

**Context.** There is no review queue yet (Phase 5). A job that
fails verification has to go somewhere.

**Decision.** The pipeline raises, the existing `except` marks the
job failed, and the error field carries the failed checks. The job
is never marked done with a bad result.

**Consequence.** Verification failures are visible in the API
(`status: failed`, error names the check) instead of silent.

## ADR-006 — Verdicts are reject / review / auto_approve, with budgets

**Context.** A finished job is not simply good or bad. Some jobs
cannot produce a summary at all, some finished but should not ship
unseen, and some are fine.

**Decision.** `src/policy.py` decides: reject for no speech or
malformed segments; review for unverifiable or over-budget cost,
ungrounded claims, a copy summary, chunks over the word limit,
chapters outside the transcript, empty or duplicate key points,
and failed verification; auto_approve otherwise. Per-job budget
$0.05, daily budget $1.00 — the same limits ExtractEval uses, so
the numbers stay comparable.

**Consequence.** Phase 1 has no review state, so review verdicts
come out as failed jobs (over-blocked, 19 of 55 cases). Phase 3
adds gates that route to review instead.

## ADR-007 — Grounding is word overlap, not meaning

**Context.** Checking whether a summary is "in the transcript"
needs a deterministic rule a test can re-run.

**Decision.** A key point is grounded when at least half of its
content words (longer than 3 letters, minus stopwords) appear in
the transcript. A summary is a copy when it shares 90% of its
words with the transcript and is at least 80% as long.

**Consequence.** Invented claims are caught. Paraphrases that swap
every word read as ungrounded even when true — an honest limit,
documented in DATA.md, not a hidden one.

## ADR-008 — The verdict routes the job; the pipeline does not decide

**Context.** Phase 1's verification failed the job on any bad
check, and Phase 2 measured 19 over-blocks: jobs that should have
gone to review instead failed outright.

**Decision.** `src/policy.py::verdict_for_job` is the single source
of truth: it runs the gates and the verification and returns
auto_approve, review, or reject. The pipeline only routes on the
answer — done, review, or failed. The gates live in
`src/gates.py` as one function each, so every rule is unit-tested
in isolation and the policy stays a composer.

**Consequence.** The pipeline matches ground truth 55/55 on the
messy cases. The generator and the pipeline share the policy, so
that number is a routing check, not an independent validation —
the policy's rules are validated separately by their own tests.

## ADR-009 — The mock echoes content, it does not think

**Context.** The old mock returned one blob of echoed prompt text.
Every map_reduce job came out with no key points, and the Phase 3
gates rightly sent it to review — the default local backend could
never produce a shippable job.

**Decision.** The mock answers each strategy in its own shape
(bullets for map, JSON for reduce, summary plus bullets for stuff
and refine), built from the words in the prompt, so its output is
grounded in the transcript by construction.

**Consequence.** Local runs with the mock now complete as done.
The mock is still a mock: it echoes, it does not think, and its
summaries are only as good as the words it is given.

## ADR-010 — The copy check needs a transcript worth copying

**Context.** A ten-word transcript summarized in ten words tripped
the copy check: any summary of a tiny transcript is most of the
transcript.

**Decision.** The copy check applies only when the transcript has
at least 30 words. Below that the distinction between a summary
and a copy is meaningless, and flagging it would only add noise
to the review queue.

## ADR-011 — Approve ships, reject fails, twice is a 409

**Context.** A job in review needs a human decision, and the
decision has to mean the same thing every time it is made.

**Decision.** Approve moves the job to done (it ships, and the
result endpoint serves it); reject moves it to failed. The
review item is marked decided with the decision and timestamp,
and a second decision on the same item raises
AlreadyDecidedError, which the API returns as 409. Queueing the
same job twice returns the existing item, never a duplicate.

**Consequence.** A decision is final and auditable. There is no
undo; a wrongly rejected job has to be re-run.

## ADR-012 — The store is an index, not the source of truth

**Context.** The JSON job files are v0.1.0 behavior; the API's
status and result endpoints read them. The store exists for the
review queue, the dashboard, and the daily budget.

**Decision.** The JSON files stay the source of truth. The
pipeline writes to the store best-effort: a store failure logs
a warning and never fails a job. Every store operation opens its
own short-lived connection, because a shared connection fails
on Flask's worker threads while the test client passes — the
same bug the ExtractEval smoke test caught.

**Consequence.** If the store is lost, the jobs are not: the JSON
files still hold every result. The review queue is the only
thing that would need rebuilding.

## ADR-013 — The daily budget is enforced at completion

**Context.** The per-job budget ($0.05) is a gate on the result.
The daily budget ($1.00) needs a day's spend added up, which
only the store can do.

**Decision.** The pipeline checks the daily budget after the
verdict, when the job's cost is known: if today's spend plus
this job's cost would pass $1.00, the job goes to review with
the reason "daily budget $1.00 would be exceeded". The check
reads the store; if the store is unreadable, the job ships and
the failure is logged, because failing a good job over a broken
index is worse than an unenforced budget for one day.

**Consequence.** A day's spend can only be exceeded by jobs that
were already running when the budget ran out, never by a new
approval.
