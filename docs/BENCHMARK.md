# Benchmark

Baseline (v0.1.0 behavior: verification off, every finished job ships) vs the optimised Phase 3 pipeline (verdict routing) on the 55 messy cases. Latency is wall-clock per case for the fake pipeline run — both paths run the same fake client, so it measures pipeline overhead, not production latency; Whisper and a real LLM would dominate both.

| Metric | Baseline | Optimised |
|---|---|---|
| Accuracy | 16/55 (29.1%) | 55/55 (100.0%) |
| Errors escaped | 39 | 0 |
| Auto-approve precision | 20.4% | 100.0% |
| Approved spend | $2.4488 | $0 |
| Shipped at unverifiable cost | 8 cases | 0 cases |
| Latency mean / p50 / p95 (ms) | 1.614 / 1.142 / 1.653 | 1.544 / 1.492 / 2.325 |

The baseline's $2.4488 approved spend is $0.4488 of real over-budget work (4 cases on llama-3.3-70b-versatile at $0.59/$0.79 per 1M tokens) plus $2 of fabricated cost records (4 stale-price cases whose recorded $0.50 calls were really $0). The optimised path ships only the 10 clean cases, all on the free tier, so its approved spend is $0.

See `docs/FAILURE_ANALYSIS.md` for where the baseline goes wrong and the honest limits of the optimised path.
