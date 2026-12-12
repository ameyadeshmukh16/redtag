"""Provider-agnostic LLM client.

The LLM only *suggests* (attack ideas, explanations, fix drafts). Nothing it returns is trusted
until validated by Pydantic and, for fixes, replayed on the engine.

Providers (LLM_PROVIDER):
  openrouter  default; OpenAI-compatible API, free models by default (no spend)
  openai      OpenAI-compatible API (paid)
  anthropic   Anthropic Messages API (paid)

Env:
  LLM_PROVIDER, LLM_API_KEY, LLM_MODEL, LLM_FALLBACK_MODELS (comma list, OpenRouter only),
  LLM_BASE_URL (optional override), LLM_TIMEOUT_S (default 90)
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

DEFAULTS = {
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "model": "google/gemma-4-31b-it:free",
        "fallbacks": "nvidia/nemotron-3-ultra-550b-a55b:free,openrouter/free",
    },
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-5-mini", "fallbacks": ""},
    "anthropic": {"base_url": "https://api.anthropic.com/v1", "model": "claude-sonnet-5-5", "fallbacks": ""},
}


class LLMUnavailable(RuntimeError):
    """No key configured or the provider failed; callers must degrade gracefully."""


class EmptyReply(LLMUnavailable):
    """The model returned no content (e.g. a reasoning model spent the token budget). Retryable."""


@dataclass
class LLMCall:
    provider: str
    model: str
    latency_s: float
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cost_usd: float | None = None


@dataclass
class LLMClient:
    provider: str
    api_key: str
    model: str
    base_url: str
    fallbacks: list[str] = field(default_factory=list)
    timeout_s: float = 90.0
    transport: httpx.BaseTransport | None = None  # injectable for tests
    calls: list[LLMCall] = field(default_factory=list)

    @classmethod
    def from_env(cls, transport: httpx.BaseTransport | None = None) -> "LLMClient":
        provider = (os.environ.get("LLM_PROVIDER") or "openrouter").strip().lower()
        if provider not in DEFAULTS:
            raise ValueError(f"Unknown LLM_PROVIDER {provider!r}; expected one of {sorted(DEFAULTS)}")
        d = DEFAULTS[provider]
        fallbacks = os.environ.get("LLM_FALLBACK_MODELS", d["fallbacks"]) or ""
        return cls(
            provider=provider,
            api_key=(os.environ.get("LLM_API_KEY") or "").strip(),
            model=(os.environ.get("LLM_MODEL") or d["model"]).strip(),
            base_url=(os.environ.get("LLM_BASE_URL") or d["base_url"]).rstrip("/"),
            fallbacks=[m.strip() for m in fallbacks.split(",") if m.strip()],
            timeout_s=float(os.environ.get("LLM_TIMEOUT_S", "90")),
            transport=transport,
        )

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    # ---- low level -------------------------------------------------------
    def _http(self) -> httpx.Client:
        return httpx.Client(timeout=self.timeout_s, transport=self.transport)

    def complete(self, system: str, user: str, max_tokens: int | None = None) -> str:
        max_tokens = max_tokens or int(os.environ.get("LLM_MAX_TOKENS", "4000"))
        if not self.available:
            raise LLMUnavailable(f"LLM_API_KEY is not set for provider {self.provider}")
        t0 = time.monotonic()
        try:
            if self.provider == "anthropic":
                text, usage, model = self._anthropic(system, user, max_tokens)
            else:
                text, usage, model = self._openai_compatible(system, user, max_tokens)
        except httpx.HTTPError as e:
            raise LLMUnavailable(f"{self.provider} request failed: {e}") from e
        self.calls.append(
            LLMCall(
                provider=self.provider,
                model=model,
                latency_s=round(time.monotonic() - t0, 3),
                prompt_tokens=usage.get("prompt_tokens") or usage.get("input_tokens"),
                completion_tokens=usage.get("completion_tokens") or usage.get("output_tokens"),
                cost_usd=usage.get("cost"),
            )
        )
        return text

    def _openai_compatible(self, system: str, user: str, max_tokens: int):
        body: dict = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens,
            "temperature": 0.2,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if self.provider == "openrouter":
            if self.fallbacks:
                body["models"] = [self.model, *self.fallbacks]  # OpenRouter model fallback routing
            body["usage"] = {"include": True}
            # free routing can land on a reasoning model; keep its hidden reasoning short so the answer fits
            body["reasoning"] = {"effort": os.environ.get("LLM_REASONING_EFFORT", "low"), "exclude": True}
            headers["X-Title"] = "RedTag"
        with self._http() as c:
            r = c.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
        if r.status_code >= 400:
            raise LLMUnavailable(f"{self.provider} {r.status_code}: {r.text[:500]}")
        data = r.json()
        if "error" in data:
            raise LLMUnavailable(f"{self.provider} error: {data['error']}")
        choice = data["choices"][0]
        text = choice["message"].get("content") or ""
        if not text.strip():
            raise EmptyReply(f"empty content from {data.get('model')} (finish_reason={choice.get('finish_reason')})")
        return text, data.get("usage") or {}, data.get("model", self.model)

    def _anthropic(self, system: str, user: str, max_tokens: int):
        body = {
            "model": self.model,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "max_tokens": max_tokens,
        }
        headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}
        with self._http() as c:
            r = c.post(f"{self.base_url}/messages", json=body, headers=headers)
        if r.status_code >= 400:
            raise LLMUnavailable(f"anthropic {r.status_code}: {r.text[:500]}")
        data = r.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return text, data.get("usage") or {}, data.get("model", self.model)

    # ---- structured ------------------------------------------------------
    def complete_json(self, system: str, user: str, schema: type[T], retries: int = 2) -> T:
        """Ask for JSON matching `schema`; validate with Pydantic; retry with the error on failure."""
        schema_json = json.dumps(schema.model_json_schema())
        sys_msg = (
            f"{system}\n\nRespond with ONE JSON object only, no prose, no markdown fences. "
            f"It must validate against this JSON Schema:\n{schema_json}"
        )
        prompt, last_err = user, None
        for _ in range(retries + 1):
            try:
                raw = self.complete(sys_msg, prompt)
            except EmptyReply as e:
                last_err = e
                continue
            try:
                return schema.model_validate(extract_json(raw))
            except (ValueError, ValidationError) as e:
                last_err = e
                prompt = (
                    f"{user}\n\nYour previous answer was invalid ({str(e)[:400]}). "
                    "Return only the corrected JSON object."
                )
        raise LLMUnavailable(f"LLM did not return valid {schema.__name__} JSON: {last_err}")


def extract_json(text: str) -> dict:
    """Pull the first JSON object out of a model reply (tolerates fences and leading prose)."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in reply")
    depth, in_str, esc = 0, False, False
    for i, ch in enumerate(text[start:], start):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    raise ValueError("unterminated JSON object in reply")
