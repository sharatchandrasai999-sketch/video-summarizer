"""What an LLM call costs (Phase 1).

The default model (openai/gpt-oss-120b on Groq's free tier) costs $0,
the mock costs $0 by construction, and a self-hosted vLLM server has
no per-token bill — so those three price at exactly zero. Every other
model is unverifiable: the table only lists prices someone has
checked, and a made-up price is worse than an honest "unknown".
Cost math is Decimal; None means "cannot be verified", never $0.
"""

from __future__ import annotations

from decimal import Decimal

# USD per 1M tokens (input, output). Only models whose price is known
# belong here. gpt-oss-120b is free on Groq's free tier. llama-3.3
# 70B is $0.59 / $0.79 on Groq list price (checked 2026-11-29 against
# Groq's published rate card via several secondary sources).
PRICES: dict[str, tuple[Decimal, Decimal]] = {
    "openai/gpt-oss-120b": (Decimal(0), Decimal(0)),
    "llama-3.3-70b-versatile": (Decimal("0.59"), Decimal("0.79")),
}

FREE_BACKENDS = {"mock", "vllm"}


def cost_for_call(
    backend: str,
    model: str,
    prompt_tokens: int | None,
    completion_tokens: int | None,
) -> Decimal | None:
    """Cost of one call, or None when it cannot be verified.

    A call with no token counts cannot be priced (except the mock,
    which is $0 by construction). A model with no price entry cannot
    be priced either. Both cases return None — never a free pass.
    """
    if backend == "mock":
        return Decimal(0)
    if backend in FREE_BACKENDS:
        return Decimal(0)
    if prompt_tokens is None or completion_tokens is None:
        return None
    prices = PRICES.get(model)
    if prices is None:
        return None
    per_in, per_out = prices
    cost = (Decimal(prompt_tokens) * per_in + Decimal(completion_tokens) * per_out) / Decimal(
        1_000_000
    )
    return cost.quantize(Decimal("0.000001"))
