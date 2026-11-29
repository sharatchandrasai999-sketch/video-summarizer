"""Talk to the LLM (Mixtral) and run the chosen prompt strategy.

Backends:
- MockClient        no model, placeholder output (tests / dry runs)
- OpenAICompatClient any OpenAI-style chat API (a vLLM server on your GPU box)
- GroqClient         free hosted Mixtral through the Groq API
"""

import json
import re
import time
from decimal import Decimal

import requests

from src import prompts
from src.llm_cost import cost_for_call
from src.schemas import LLMCall


class LLMClient:
    """Every call is recorded (tokens, cost, duration) on self.calls.

    v0.1.0 threw the API's token counts away; Phase 1 keeps them so
    the cost can be recomputed and verified.
    """

    def __init__(self) -> None:
        self.calls: list[LLMCall] = []

    def complete(self, system: str, user: str) -> str:
        raise NotImplementedError


class MockClient(LLMClient):
    """Free, deterministic, and now actually shippable. (Phase 3)

    The old mock echoed the prompt back as one blob, so every
    map_reduce job came out with no key points and the Phase 3 gates
    rightly sent it to review. This mock answers each strategy in
    its own shape — bullets for map, JSON for reduce, summary plus
    bullets for stuff and refine — built from the words in the
    prompt, so the output is grounded in the transcript by
    construction. It is still a mock: it echoes, it does not think.
    """

    backend = "mock"
    model = "mock"

    def complete(self, system: str, user: str) -> str:
        self.calls.append(
            LLMCall(
                backend=self.backend,
                model=self.model,
                prompt_tokens=len(system.split()) + len(user.split()),
                completion_tokens=100,
                cost_usd=Decimal(0),
                duration_s=0.0,
            )
        )
        if "Reply with JSON only" in user:
            # reduce step: build the JSON from the mapped parts
            parts = user.split("PART SUMMARIES:\n", 1)[1]
            words = parts.replace("-", " ").split()
            points = [" ".join(words[i : i + 6]) for i in (0, 6)]
            return json.dumps(
                {
                    "summary": " ".join(words[:20]) + ".",
                    "key_points": [p for p in points if p],
                    "chapters": [{"title": "Part 1", "part": 1}],
                }
            )
        if "NEXT PART:\n" in user:
            # refine step: fold the new part into the summary so far.
            # The summary so far may itself be bullets (the first
            # refine call uses the map prompt), so write prose from
            # its words plus the new chunk's, then one fresh bullet.
            chunk = user.split("NEXT PART:\n", 1)[1]
            words = chunk.split()
            existing = user.split("Here is the summary of a video so far:\n", 1)[1].split(
                "\n\nNow read"
            )[0]
            summary_words = (existing.replace("-", " ").split() + words)[:20]
            return " ".join(summary_words) + ".\n\n- " + " ".join(words[:6])
        if "PART:\n" in user:
            # map step: bullets from the chunk text
            chunk = user.split("PART:\n", 1)[1]
            words = chunk.split()
            bullets = [
                "- " + " ".join(words[:8]),
                "- " + " ".join(words[8:16]),
            ]
            return "\n".join(b for b in bullets if b.strip("- ").strip())
        if "TRANSCRIPT:\n" in user:
            # stuff / first refine step: summary plus bullets
            text = user.split("TRANSCRIPT:\n", 1)[1]
            words = text.split()
            bullets = [
                "- " + " ".join(words[:6]),
                "- " + " ".join(words[6:12]),
            ]
            return (
                " ".join(words[:20])
                + ".\n\n"
                + "\n".join(b for b in bullets if b.strip("- ").strip())
            )
        snippet = user.replace("\n", " ")[:160]
        return f"[mock summary] {snippet} ..."


class OpenAICompatClient(LLMClient):
    backend = "vllm"

    def __init__(self, base_url: str, api_key: str, model: str, timeout: int = 300):
        super().__init__()
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def complete(self, system: str, user: str) -> str:
        t0 = time.perf_counter()
        resp = requests.post(
            self.url,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0.3,
            },
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        usage = data.get("usage") or {}
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        self.calls.append(
            LLMCall(
                backend=self.backend,
                model=self.model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_usd=cost_for_call(self.backend, self.model, prompt_tokens, completion_tokens),
                duration_s=time.perf_counter() - t0,
            )
        )
        return data["choices"][0]["message"]["content"].strip()


class GroqClient(OpenAICompatClient):
    backend = "groq"

    def __init__(self, api_key: str, model: str = "openai/gpt-oss-120b"):
        super().__init__("https://api.groq.com/openai/v1", api_key, model)


def make_client(settings) -> LLMClient:
    backend = settings.llm_backend
    if backend == "groq":
        if not settings.groq_api_key:
            raise RuntimeError("LLM_BACKEND=groq needs GROQ_API_KEY set")
        return GroqClient(settings.groq_api_key, settings.llm_model)
    if backend == "vllm":
        return OpenAICompatClient(settings.vllm_url, settings.vllm_api_key, settings.llm_model)
    if backend == "mock":
        return MockClient()
    raise RuntimeError(f"Unknown LLM_BACKEND: {backend}")


def summarize(chunks, strategy: str, client: LLMClient) -> dict:
    if strategy not in prompts.STRATEGIES:
        raise ValueError(f"Unknown strategy {strategy!r}, pick one of {prompts.STRATEGIES}")
    if strategy == "stuff":
        return _run_stuff(chunks, client)
    if strategy == "map_reduce":
        return _run_map_reduce(chunks, client)
    return _run_refine(chunks, client)


def _run_stuff(chunks, client):
    transcript = "\n".join(c["text"] for c in chunks)
    raw = client.complete(prompts.SYSTEM, prompts.stuff_prompt(transcript))
    return _parse_loose(raw)


def _run_map_reduce(chunks, client):
    mapped = []
    for i, chunk in enumerate(chunks, 1):
        out = client.complete(
            prompts.SYSTEM, prompts.map_prompt(chunk["text"], chunk["start"], chunk["end"])
        )
        mapped.append(f"--- Part {i} ---\n{out}")
    raw = client.complete(prompts.SYSTEM, prompts.reduce_prompt("\n".join(mapped)))
    result = _parse_json(raw)
    chapters = result.get("chapters") or [
        {"title": f"Part {i + 1}", "start": c["start"]} for i, c in enumerate(chunks)
    ]
    return {
        "summary": result.get("summary", raw),
        "key_points": result.get("key_points", []),
        "chapters": chapters,
    }


def _run_refine(chunks, client):
    summary = client.complete(
        prompts.SYSTEM, prompts.map_prompt(chunks[0]["text"], chunks[0]["start"], chunks[0]["end"])
    )
    for chunk in chunks[1:]:
        summary = client.complete(prompts.SYSTEM, prompts.refine_prompt(summary, chunk["text"]))
    return _parse_loose(summary)


def _parse_loose(raw: str) -> dict:
    """Split 'summary, then dash bullets' text into a result dict."""
    lines = [ln.strip() for ln in raw.splitlines()]
    summary_lines, points = [], []
    for ln in lines:
        if re.match(r"^[-*\u2022]\s+", ln):
            points.append(re.sub(r"^[-*\u2022]\s+", "", ln))
        elif ln:
            summary_lines.append(ln)
    return {
        "summary": " ".join(summary_lines),
        "key_points": points,
        "chapters": [],
    }


def _parse_json(raw: str) -> dict:
    """Pull a JSON object out of model output, even with extra text around it."""
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        return {}
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}
