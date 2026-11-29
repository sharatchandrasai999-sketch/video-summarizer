"""Typed records for the production layer (Phase 1).

These validate the shapes the v0.1.0 code already produces — segments,
chunks, summaries, job records — without changing them. Money is
Decimal; floats are converted with Decimal(str(...)) at the boundary,
and costs are stored as strings in the JSON job files.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

JobStatus = Literal[
    "queued", "extracting", "transcribing", "summarizing", "done", "failed", "review"
]


class Segment(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str

    def model_post_init(self, __context: Any, /) -> None:
        if self.end < self.start:
            raise ValueError("segment end must not precede start")


class Chunk(BaseModel):
    text: str
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    words: int = Field(ge=0)


class Chapter(BaseModel):
    title: str
    start: float | None = None
    part: int | None = None


class SummaryResult(BaseModel):
    summary: str
    key_points: list[str] = Field(default_factory=list)
    chapters: list[Chapter] = Field(default_factory=list)


class LLMCall(BaseModel):
    backend: str
    model: str
    prompt_tokens: int | None = Field(default=None, ge=0)
    completion_tokens: int | None = Field(default=None, ge=0)
    # None means "cannot be verified" (unknown model, or the API did
    # not report token counts). None is never silently $0.
    cost_usd: Decimal | None = Field(default=None, ge=0)
    duration_s: float = Field(default=0.0, ge=0)


class JobResult(BaseModel):
    summary: str
    key_points: list[str] = Field(default_factory=list)
    chapters: list[Chapter] = Field(default_factory=list)
    transcript: str = ""
    segments: list[Segment] = Field(default_factory=list)
    chunks: list[Chunk] = Field(default_factory=list)
    strategy: str = ""
    llm_calls: list[LLMCall] = Field(default_factory=list)
    # None when any call's cost is unverifiable.
    total_cost_usd: Decimal | None = Field(default=None, ge=0)
    # Why the job went to review (empty when auto-approved). Filled
    # by the pipeline from the verdict; read by the review queue.
    gate_reasons: list[str] = Field(default_factory=list)


class JobRecord(BaseModel):
    job_id: str
    filename: str
    strategy: str
    status: JobStatus
    progress: int = Field(ge=0, le=100)
    created_at: float = Field(ge=0)
    error: str | None = None
    result: JobResult | None = None
    audit: list[str] = Field(default_factory=list)


class CheckResult(BaseModel):
    name: str
    passed: bool
    detail: str = ""


class VerificationResult(BaseModel):
    passed: bool
    checks: list[CheckResult] = Field(default_factory=list)
