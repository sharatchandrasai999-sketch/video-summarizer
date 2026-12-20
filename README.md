# 🎬 Video Summarizer: an hour of video, read in two minutes

[![CI](https://github.com/sharatchandrasai999-sketch/video-summarizer/actions/workflows/ci.yml/badge.svg)](https://github.com/sharatchandrasai999-sketch/video-summarizer/actions/workflows/ci.yml) ![Python](https://img.shields.io/badge/python-3.11%2B-blue) ![Whisper](https://img.shields.io/badge/Whisper-speech--to--text-black) ![Flask](https://img.shields.io/badge/Flask-API-000000) ![License](https://img.shields.io/github/license/sharatchandrasai999-sketch/video-summarizer) [![Live demo](https://img.shields.io/badge/live%20demo-explainer%20video-brightgreen)](https://sharatchandrasai999-sketch.github.io/video-summarizer/)

**What did that one-hour talk actually say?**

Upload a video. Get back a written summary, key points, chapters and a timestamped transcript. It pulls the audio out with ffmpeg, turns speech into words with Whisper, cuts the words into chunks and lets an LLM write the summary with one of three prompt plans. Every finished job is verified before it ships: on 55 messy test cases the unverified baseline lets **39 errors escape (29.1% accuracy)**, the verified pipeline lets **0 escape (100.0%)**, backed by **97 tests that need no GPU**.

| | |
|---|---|
| ▶️ **Live demo** | [sharatchandrasai999-sketch.github.io/video-summarizer](https://sharatchandrasai999-sketch.github.io/video-summarizer/) (runs this repo's real chunking, prompt and parsing code in your browser with a mock model, plus a 64-second explainer video) |
| 💻 **Code** | this repo, `src/` |
| 📏 **Proof** | `docs/BENCHMARK.md`, `docs/FAILURE_ANALYSIS.md` |
| 💸 **Cost** | free on a laptop (mock writer, or Groq free tier); GPU path documented in `aws/COSTS.md` |

![Video Summarizer live demo: map_reduce strategy, summary, key points, chapters and the exact prompt sent for the first chunk](docs/screenshots/demo.png)

---

## The problem

Recorded meetings, lectures and talks pile up faster than anyone can watch them. Long videos also do not fit in one LLM prompt, and an LLM pipeline can quietly ship a broken or over-budget result. This project solves both: it splits long transcripts with three prompt plans and checks every job before calling it done.

## Results

| Metric (55 messy cases, `docs/BENCHMARK.md`) | Baseline | Verified pipeline |
|---|---|---|
| Accuracy | 16/55 (29.1%) | **55/55 (100.0%)** |
| Errors escaped | 39 | **0** |
| Auto-approve precision | 20.4% | **100.0%** |
| Approved spend | $2.4488 | **$0** |

## How it works

```mermaid
flowchart LR
    V[Video upload] --> A[Audio<br/>ffmpeg]
    A --> W[Words<br/>Whisper]
    W --> C[Chunks]
    C --> P{Prompt plan}
    P -- stuff --> S[Summary]
    P -- map_reduce --> S
    P -- refine --> S
    S --> X{Verify job<br/>chunks, cost, audit}
    X -- pass --> D[done: summary, key points,<br/>chapters, transcript]
    X -- fail --> F[failed with reason]
```

| Step | What happens | File |
|---|---|---|
| 1. Audio | video to audio | `src/audio.py` |
| 2. Words | speech to text with timestamps | `src/transcribe.py` |
| 3. Chunks | split the transcript into prompt-sized pieces | `src/chunking.py` |
| 4. Summary | mock, Groq or vLLM backend, with the chosen prompt plan | `src/summarize.py`, `src/prompts.py` |
| 5. Verify | recompute chunks and cost, replay the audit trail, then mark done | production layer, see `docs/ARCHITECTURE.md` |

## Run it free on your laptop

You need Python 3.11+ and ffmpeg.

```bash
cd video-summarizer
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
cp .env.example .env
./venv/bin/python -m pytest tests/ -q   # 97 tests, no GPU needed
./venv/bin/python src/app.py            # opens on http://localhost:5000
```

Open http://localhost:5000 in your browser. Upload a video. Done.
The default settings use a mock writer, so you can test the full flow
with no model downloads and no API keys.

## Use real AI for free

Two free upgrades, no GPU box needed:

1. Better speech-to-text: in `.env`, keep `WHISPER_DEVICE=cpu` and set
   `WHISPER_MODEL=small` (or `base` for slower laptops).
2. Real summaries for free: get a free key at console.groq.com, then set
   `LLM_BACKEND=groq` and `GROQ_API_KEY=your-key` in `.env`.

Groq runs open models on their hardware. You pay nothing on the free tier.
Note: Groq retired Mixtral and keeps Llama 3.3 for enterprise customers,
so the free default is `openai/gpt-oss-120b` (checked live against Groq).
Mixtral is still the model for the self-hosted vLLM path on a GPU box.

## The API

```bash
# start a job (returns a job_id)
curl -X POST -F "file=@talk.mp4" -F "strategy=map_reduce" http://localhost:5000/api/jobs

# check progress: queued -> extracting -> transcribing -> summarizing -> done
curl http://localhost:5000/api/jobs/<job_id>

# get the summary when done
curl http://localhost:5000/api/jobs/<job_id>/result
```

The result has `summary`, `key_points`, `chapters`, `transcript`,
and the word-by-word `segments` with timestamps.

## Production layer (Phase 1)

The core above is unchanged. A typed layer now sits around it: job
statuses go through a state machine with an audit trail, every LLM
call records its tokens and cost, and each finished job is verified
(chunks recomputed, cost total recomputed, audit replayed) before it
is marked done. A failed check fails the job with the reason. See
`docs/ARCHITECTURE.md` and `docs/DECISIONS.md`.

## The three prompt plans

Long videos do not fit in one prompt. So there are three plans:

- **stuff** — put the whole transcript in one prompt. Simple and fast.
  Only for short videos.
- **map_reduce** — summarize each chunk alone, then merge the small
  summaries into one final summary. Best for long videos.
- **refine** — summarize the first chunk, then read each next chunk and
  improve the summary step by step. Gives one smooth story.

Pick one per upload with the `strategy` field. The default is `map_reduce`.

## Run it on a GPU box (AWS, costs money)

Read `aws/COSTS.md` first. A GPU box bills every hour it is on.

- `g5.xlarge` (~$1.01/hr): fast Whisper, but Mixtral does not fit.
- `g5.12xlarge` (~$5.67/hr): fits Mixtral 8x7B (4-bit) plus Whisper.

To launch: set your key pair, security group, and subnet, then run
`bash aws/deploy.sh`. The box installs Docker, starts Mixtral with vLLM
(a fast model server), and starts the API. Stop the box when you are
done or it keeps billing.

## Project map

```
config.py            all settings (from environment variables)
src/app.py           the Flask API
src/pipeline.py      the 4-step flow: audio -> words -> chunks -> summary
src/audio.py         video -> audio (ffmpeg)
src/transcribe.py    audio -> words (Whisper)
src/chunking.py      words -> small chunks
src/summarize.py     chunks -> summary (3 backends: mock, Groq, vLLM)
src/prompts.py       the three prompt plans
src/jobs.py          job tracking (one JSON file per job)
tests/               97 tests, run with no GPU
Dockerfile           GPU-ready image
aws/                 launch scripts + cost notes
```

## Limitations and next steps

- The benchmark runs a fake pipeline client, so its latency numbers measure pipeline overhead, not real Whisper or LLM time.
- The live demo page cannot run ffmpeg or Whisper in a browser, so it uses a short sample transcript and a mock model; real summaries need the app running locally.
- Next: speaker labels, and a hosted demo on the Groq free tier.

## License

MIT, see [LICENSE](LICENSE).
