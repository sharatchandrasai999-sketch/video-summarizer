"""A fake LLM client for eval cases.

Returns canned responses in order and records one LLMCall per call
from the case's per-call metadata (backend, model, token counts).
The cost is computed with the real cost_for_call, so an unknown
model or missing tokens records None exactly like the real clients.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.llm_cost import cost_for_call
from src.schemas import LLMCall
from src.summarize import LLMClient


class FakeClient(LLMClient):
    def __init__(self, responses: list[str], calls_meta: list[dict]):
        super().__init__()
        self._responses = list(responses)
        self._meta = list(calls_meta)
        self._i = 0

    def complete(self, system: str, user: str) -> str:
        if self._i >= len(self._responses):
            raise RuntimeError(f"FakeClient ran out of responses (call {self._i})")
        meta = self._meta[self._i] if self._i < len(self._meta) else {}
        text = self._responses[self._i]
        self._i += 1
        backend = meta.get("backend", "mock")
        model = meta.get("model", "mock")
        prompt_tokens = meta.get("prompt_tokens")
        completion_tokens = meta.get("completion_tokens")
        self.calls.append(
            LLMCall(
                backend=backend,
                model=model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_usd=cost_for_call(backend, model, prompt_tokens, completion_tokens),
                duration_s=0.0,
            )
        )
        return text
