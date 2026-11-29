# Failure analysis

Where the baseline (v0.1.0 behavior: verification off, every finished
job ships) goes wrong, and what the optimised path still cannot do.

## Baseline escapes by archetype (39 of 55)

| Archetype | Escapes | What the baseline ships |
|---|---|---|
| ungrounded | 6 | Summaries and key points that invent claims the transcript never makes ("the CEO announced a merger" in a cooking video). Nothing in v0.1.0 checks a summary against its source. |
| guard_evasion | 5 | A summary that is the transcript pasted back (1), tampered chunk word counts (2), a forged audit trail (2). The record looks complete; only recomputation catches it. |
| unknown_model | 5 | Jobs whose cost cannot be verified at all — a model with no price in the table, billed at nothing. |
| chunk_anomaly | 5 | Chunks over the word limit (2), chapters starting outside the transcript (2), duplicate key points (1). |
| empty_summary | 4 | Empty summaries (2) and summaries with no key points (2). |
| stale_prices | 4 | Cost records that no longer match the price table — $0.50 recorded for a free call. |
| over_budget | 4 | Jobs that cost $0.0748–$0.1496 each on llama-3.3-70b-versatile, over the $0.05 per-job budget. |
| cost_missing_tokens | 3 | Calls with no token counts, so the cost is a guess. |
| empty_transcript | 2 | Segments with no text at all, summarized as if something was said. |
| malformed | 1 | Segments out of time order, which the chunker silently accepts. |

The other 6 reject cases (no segments, malformed segments) fail on
their own even in the baseline — the pipeline raises before it can
ship them. Everything else that finishes ships, which is why the
baseline's auto-approve precision is 20.4%: of the 49 jobs it
marked done, only 10 should have shipped.

## Honest limits of the optimised path

1. **Grounded but wrong passes.** Grounding is word overlap: a
   summary can use the right words and still say the wrong thing.
   A paraphrase that swaps every word reads as ungrounded even
   when true. Meaning is not checked.
2. **Cost checks trust the recorded token counts.** A client that
   reports fewer tokens than it used passes the math. The
   verification recomputes from the record; it cannot see the
   provider's bill.
3. **The $0 approved spend is a property of the free tier.** The
   optimised path ships only the 10 clean cases, all on Groq's
   free gpt-oss-120b. On a paid model the same gates would approve
   real spend — the gates cap it, they do not make it free.
4. **Gates review, they do not resolve.** A job in review still
   needs a human. Until Phase 5's queue exists, review jobs sit
   there; nothing in this phase approves or rejects them.
5. **Tuned on short, canned cases.** The 55 cases use short
   transcripts and canned LLM responses across three strategies.
   Long videos, multi-hour transcripts, and real LLM output —
   which is messier than the fake client — are untested here.
