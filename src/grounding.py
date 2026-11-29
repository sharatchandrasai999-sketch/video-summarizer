"""Is the summary actually in the transcript? (Phase 2)

Grounding here is word overlap, not meaning: a key point is grounded
when at least half of its content words appear in the transcript.
That catches invented claims ("the CEO announced a merger" in a
cooking video) and misses paraphrases that use new words — an honest
limit, documented in DECISIONS.md. A summary that is just the
transcript pasted back is flagged separately: grounded, but not a
summary.
"""

from __future__ import annotations

import re

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "to",
        "in",
        "is",
        "it",
        "its",
        "this",
        "that",
        "these",
        "those",
        "was",
        "were",
        "are",
        "be",
        "been",
        "being",
        "with",
        "for",
        "on",
        "at",
        "by",
        "from",
        "as",
        "not",
        "no",
        "do",
        "does",
        "did",
        "have",
        "has",
        "had",
        "will",
        "would",
        "can",
        "could",
        "should",
        "you",
        "your",
        "we",
        "our",
        "they",
        "their",
        "he",
        "she",
        "her",
        "his",
        "him",
        "i",
        "me",
        "my",
    ]
)

MIN_GROUNDING_RATIO = 0.5


def content_words(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w for w in words if len(w) > 3 and w not in STOPWORDS}


def grounding_ratio(text: str, transcript: str) -> float:
    words = content_words(text)
    if not words:
        return 1.0
    transcript_words = content_words(transcript)
    return len(words & transcript_words) / len(words)


def is_grounded(text: str, transcript: str) -> bool:
    return grounding_ratio(text, transcript) >= MIN_GROUNDING_RATIO


def ungrounded_points(key_points: list[str], transcript: str) -> list[str]:
    return [p for p in key_points if not is_grounded(p, transcript)]


def is_summary_copy(summary: str, transcript: str) -> bool:
    """True when the "summary" is basically the transcript pasted back.

    A real summary is much shorter than its transcript, so the bar is
    high: the summary must cover nearly all of the transcript's words.
    A two-sentence summary of a four-sentence transcript is a summary,
    not a copy, and must not trip this check. Below 30 transcript
    words the distinction is meaningless — any summary of ten words
    is most of the transcript — so the check does not apply.
    """
    if len(transcript.split()) < 30:
        return False
    summary_words = content_words(summary)
    transcript_words = content_words(transcript)
    if not summary_words or not transcript_words:
        return False
    overlap = len(summary_words & transcript_words) / len(summary_words)
    length_ratio = len(summary.split()) / max(1, len(transcript.split()))
    return overlap >= 0.9 and length_ratio >= 0.8
