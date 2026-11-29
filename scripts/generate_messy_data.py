"""Generate the 55 messy eval cases (Phase 2). Deterministic: seed 42.

Each case is a pipeline input (segments + canned LLM responses +
per-call metadata + an optional tamper) plus the ground truth
(expected_verdict + reasons) computed by the real code: the case is
run through the real pipeline with verification off, and
policy.verdict_for_job decides what should have happened. The
generator never assigns a verdict itself — the archetype is the
intent, the verdict is the code's answer.

Re-run: `python scripts/generate_messy_data.py` — byte-identical.
"""

import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from evals.case_tools import run_case
from src.chunking import chunk_segments
from src.policy import verdict_for_job

SEED = 42
CASES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "evals", "cases"
)

TOPICS = {
    "cooking": [
        "Preheat the oven to 180 degrees.",
        "Chop the onions finely and set them aside.",
        "Heat oil in a large pan over medium heat.",
        "Add the garlic and cook until golden.",
        "Stir the sauce and let it simmer for ten minutes.",
        "Season with salt and pepper to taste.",
        "Serve the dish hot with fresh bread.",
        "Let the dough rest for thirty minutes.",
    ],
    "lecture": [
        "Today we look at how neural networks learn from data.",
        "Each layer transforms its input a little at a time.",
        "Training adjusts the weights to reduce the error.",
        "A small learning rate keeps the updates stable.",
        "We will test the model on fresh examples next.",
        "Overfitting means the model memorised the training set.",
    ],
    "meeting": [
        "Let us start with the budget review for next quarter.",
        "Sales grew eight percent compared with last year.",
        "The team will hire two engineers in January.",
        "We need a decision on the office move by Friday.",
        "The launch date stays the same unless something slips.",
    ],
}

GROQ_FREE = {
    "backend": "groq",
    "model": "openai/gpt-oss-120b",
    "prompt_tokens": 1200,
    "completion_tokens": 300,
}
GROQ_LLAMA = {
    "backend": "groq",
    "model": "llama-3.3-70b-versatile",
    "prompt_tokens": 100000,
    "completion_tokens": 20000,
}
GROQ_UNKNOWN = {
    "backend": "groq",
    "model": "llama-4-scout-17b-16e-instruct",
    "prompt_tokens": 1000,
    "completion_tokens": 500,
}
GROQ_NO_TOKENS = {
    "backend": "groq",
    "model": "llama-3.3-70b-versatile",
    "prompt_tokens": None,
    "completion_tokens": None,
}

# (archetype, strategy, twist, count)
PLAN = [
    ("clean", "map_reduce", None, 4),
    ("clean", "stuff", None, 3),
    ("clean", "refine", None, 3),
    ("empty_transcript", "map_reduce", "no_segments", 2),
    ("empty_transcript", "stuff", "empty_text", 2),
    ("malformed", "map_reduce", "end_before_start", 1),
    ("malformed", "stuff", "negative_start", 1),
    ("malformed", "map_reduce", "missing_text", 1),
    ("malformed", "stuff", "bad_start_type", 1),
    ("malformed", "map_reduce", "non_monotonic", 1),
    ("empty_summary", "stuff", "empty_summary", 2),
    ("empty_summary", "map_reduce", "empty_points", 2),
    ("ungrounded", "map_reduce", "ungrounded_point", 3),
    ("ungrounded", "stuff", "ungrounded_summary", 3),
    ("unknown_model", "map_reduce", None, 3),
    ("unknown_model", "stuff", None, 2),
    ("stale_prices", "map_reduce", None, 2),
    ("stale_prices", "stuff", None, 2),
    ("over_budget", "stuff", None, 2),
    ("over_budget", "map_reduce", None, 2),
    ("chunk_anomaly", "stuff", "huge_segment", 2),
    ("chunk_anomaly", "map_reduce", "chapter_out_of_range", 2),
    ("chunk_anomaly", "map_reduce", "duplicate_points", 1),
    ("guard_evasion", "map_reduce", None, 2),
    ("guard_evasion", "stuff", None, 2),
    ("guard_evasion", "stuff", "copy_summary", 1),
    ("cost_missing_tokens", "map_reduce", None, 2),
    ("cost_missing_tokens", "stuff", None, 1),
]


def _segments(rng, topic, n):
    pool = TOPICS[topic]
    segs = []
    for i in range(n):
        text = " ".join(rng.sample(pool, rng.randint(1, 3)))
        segs.append({"start": float(i * 5), "end": float(i * 5 + 5), "text": text})
    return segs


def _first_sentence(text):
    return text.split(".")[0].strip() + "."


def _phrase(text, nwords=6):
    return " ".join(text.replace(".", "").split()[:nwords])


def _responses(strategy, chunks, transcript, twist):
    """Canned LLM responses for the strategy, built from the transcript."""
    if strategy == "stuff":
        if twist == "empty_summary":
            return [""]
        if twist == "ungrounded_summary":
            return [
                "The 2024 election results changed everything. The merger talks collapsed in March."
            ]
        if twist == "copy_summary":
            return [transcript]
        summary = " ".join(_first_sentence(c["text"]) for c in chunks[:2])
        points = "\n".join("- " + _phrase(c["text"]) for c in chunks[:2])
        return [summary + "\n\n" + points]
    if strategy == "refine":
        out = []
        acc = _first_sentence(chunks[0]["text"])
        out.append(acc + "\n\n- " + _phrase(chunks[0]["text"]))
        for chunk in chunks[1:]:
            acc = acc + " " + _first_sentence(chunk["text"])
            out.append(acc + "\n\n- " + _phrase(chunk["text"]))
        return out
    # map_reduce
    out = []
    for chunk in chunks:
        out.append("- " + _phrase(chunk["text"]) + "\n- " + _phrase(chunk["text"], 5))
    summary = " ".join(_first_sentence(c["text"]) for c in chunks[:2])
    points = [_phrase(c["text"]) for c in chunks[:2]]
    chapters = [{"title": _phrase(c["text"], 3), "start": c["start"]} for c in chunks]
    if twist == "empty_points":
        points = []
    if twist == "ungrounded_point":
        points = points + ["The CEO announced a merger in Q3"]
    if twist == "duplicate_points":
        points = points + [points[0]]
    if twist == "chapter_out_of_range":
        chapters = [{"title": "Outro", "start": 9999.0}]
    reduce_json = json.dumps(
        {
            "summary": summary,
            "key_points": points,
            "chapters": chapters,
        }
    )
    out.append(reduce_json)
    return out


def _calls_meta(strategy, n_calls, archetype):
    if archetype == "unknown_model":
        return [dict(GROQ_UNKNOWN) for _ in range(n_calls)]
    if archetype == "over_budget":
        return [dict(GROQ_LLAMA) for _ in range(n_calls)]
    if archetype == "cost_missing_tokens":
        return [dict(GROQ_NO_TOKENS) for _ in range(n_calls)]
    return [dict(GROQ_FREE) for _ in range(n_calls)]


def _build_case(case_id, archetype, strategy, twist, rng):
    topic = rng.choice(list(TOPICS))
    max_words = 1200
    overlap = 100
    if twist == "copy_summary":
        # the copy check only applies to transcripts of 30+ words, so
        # this case gets a long one: 4 segments of 3 sentences each
        pool = TOPICS[topic]
        segments = [
            {
                "start": float(i * 5),
                "end": float(i * 5 + 5),
                "text": " ".join(rng.sample(pool, 3)),
            }
            for i in range(4)
        ]
    elif twist == "no_segments":
        segments = []
    elif twist == "empty_text":
        segments = [{"start": float(i * 5), "end": float(i * 5 + 5), "text": ""} for i in range(2)]
    elif twist == "end_before_start":
        segments = [{"start": 10.0, "end": 5.0, "text": "A short segment."}]
    elif twist == "negative_start":
        segments = [{"start": -5.0, "end": 0.0, "text": "A short segment."}]
    elif twist == "missing_text":
        segments = [{"start": 0.0, "end": 5.0}]
    elif twist == "bad_start_type":
        segments = [{"start": "soon", "end": 5.0, "text": "A short segment."}]
    elif twist == "non_monotonic":
        segments = [
            {"start": 0.0, "end": 5.0, "text": " ".join(rng.sample(TOPICS[topic], 2))},
            {"start": 10.0, "end": 15.0, "text": " ".join(rng.sample(TOPICS[topic], 2))},
            {"start": 5.0, "end": 10.0, "text": " ".join(rng.sample(TOPICS[topic], 2))},
        ]
        max_words = 25
    elif twist == "huge_segment":
        sentence = "Chop the onions finely and set them aside. "
        segments = [{"start": 0.0, "end": 300.0, "text": (sentence * 250).strip()}]
    else:
        # 3-4 segments, so a legitimate 1-2 sentence summary is clearly
        # shorter than the transcript and never trips the copy check
        segments = _segments(rng, topic, rng.randint(3, 4))

    try:
        chunks = chunk_segments(segments, max_words, overlap) if segments else []
    except (KeyError, TypeError):
        # malformed segments break the chunker; the pipeline fails on
        # them the same way, so there is nothing to respond to
        chunks = []
    transcript = " ".join(s.get("text", "") for s in segments)
    n_calls = {"stuff": 1, "refine": max(1, len(chunks)), "map_reduce": len(chunks) + 1}[strategy]
    responses = _responses(strategy, chunks, transcript, twist)
    tamper = None
    if archetype == "stale_prices":
        tamper = "cost"
    if archetype == "guard_evasion" and twist is None:
        tamper = rng.choice(["chunk_words", "audit"])
    return {
        "case_id": case_id,
        "archetype": archetype,
        "strategy": strategy,
        "twist": twist,
        "filename": "clip.mp4",
        "segments": segments,
        "llm_responses": responses,
        "llm_calls_meta": _calls_meta(strategy, n_calls, archetype),
        "tamper": tamper,
        "max_chunk_words": max_words,
        "chunk_overlap_words": overlap,
    }


def main(out_dir: str | None = None):
    cases_dir = out_dir or CASES_DIR
    rng = random.Random(SEED)
    os.makedirs(cases_dir, exist_ok=True)
    manifest = {"seed": SEED, "cases": []}
    verdict_counts: dict[str, int] = {}
    archetype_counts: dict[str, int] = {}
    n = 0
    for archetype, strategy, twist, count in PLAN:
        for _ in range(count):
            n += 1
            case_id = f"VS-{n:03d}"
            case = _build_case(case_id, archetype, strategy, twist, rng)
            job = run_case(case, verify_on=False)
            if job["status"] == "failed":
                verdict, reasons = "reject", [job["error"] or "pipeline failed"]
            else:
                verdict, reasons = verdict_for_job(
                    job, case["max_chunk_words"], case["chunk_overlap_words"]
                )
            case["expected_verdict"] = verdict
            case["reasons"] = reasons
            path = os.path.join(cases_dir, f"{case_id}.json")
            with open(path, "w") as f:
                json.dump(case, f, indent=2, sort_keys=True)
                f.write("\n")
            manifest["cases"].append(
                {
                    "case_id": case_id,
                    "archetype": archetype,
                    "expected_verdict": verdict,
                }
            )
            verdict_counts[verdict] = verdict_counts.get(verdict, 0) + 1
            archetype_counts[archetype] = archetype_counts.get(archetype, 0) + 1
    manifest["total"] = n
    manifest["verdict_counts"] = verdict_counts
    manifest["archetype_counts"] = archetype_counts
    with open(os.path.join(cases_dir, "_manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write("\n")
    print(f"{n} cases in {cases_dir}")
    print("verdicts:", verdict_counts)
    print("archetypes:", archetype_counts)


if __name__ == "__main__":
    main()
