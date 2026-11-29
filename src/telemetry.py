"""Structured logging and per-stage latency (Phase 1).

structlog renders one JSON object per line, so logs are greppable and
shippable. LatencyTracker keeps the timings for one job's stages and
reports mean/p50/p95 in milliseconds.
"""

from __future__ import annotations

import logging
import statistics
import time
from collections import defaultdict
from typing import Self

import structlog

log = structlog.get_logger("video_summarizer")


def configure_logging(level: str = "INFO") -> None:
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        logger_factory=structlog.PrintLoggerFactory(),
    )


class LatencyTracker:
    def __init__(self) -> None:
        self._samples: dict[str, list[float]] = defaultdict(list)

    def record(self, stage: str, seconds: float) -> None:
        self._samples[stage].append(seconds)

    def summary(self) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = {}
        for stage, samples in self._samples.items():
            ordered = sorted(samples)
            n = len(ordered)
            p50 = ordered[int(0.50 * (n - 1))]
            p95 = ordered[int(0.95 * (n - 1))]
            out[stage] = {
                "n": n,
                "mean_ms": round(statistics.fmean(samples) * 1000, 3),
                "p50_ms": round(p50 * 1000, 3),
                "p95_ms": round(p95 * 1000, 3),
            }
        return out


class StageTimer:
    """`with StageTimer(tracker, "transcribe"):` times one stage."""

    def __init__(self, tracker: LatencyTracker, stage: str) -> None:
        self.tracker = tracker
        self.stage = stage
        self._t0 = 0.0

    def __enter__(self) -> Self:
        self._t0 = time.monotonic()
        return self

    def __exit__(self, *exc: object) -> None:
        self.tracker.record(self.stage, time.monotonic() - self._t0)
