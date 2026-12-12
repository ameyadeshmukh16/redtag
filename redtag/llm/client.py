"""Provider-agnostic LLM client.

The LLM only *suggests* (attack ideas, explanations, fix drafts). Nothing it returns is trusted
until validated by Pydantic and, for fixes, replayed on the engine.

Providers (LLM_PROVIDER):
  openrouter  default; OpenAI-compatible API, free models by default (no spend)
  openai      OpenAI-compatible API (paid)
  anthropic   Anthropic Messages API (paid)

Env:
  LLM_PROVIDER, LLM_API_KEY, LLM_MODEL, LLM_FALLBACK_MODELS (comma list),
  LLM_BASE_URL (optional override), LLM_TIMEOUT_S (per request, default 90),
  LLM_BUDGET_S (whole structured request incl. fallbacks, default 120)

Free models fail in ways a router does not catch: upstream rate limits (429) and reasoning models that spend the
whole token budget and return nothing. complete_json therefore walks the model list itself, one model per request,
moving on at once on those failures, and records every attempt. Re-check the list with `python -m redtag.llm.bench`.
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
        # Benchmarked 2026-12-12 on the real fix prompt: muse-ember valid 2/2 in ~5.5 s; gemma models 429 upstream;
        # nemotron-3-ultra valid but 60-90 s; lightning / super-vl / flint return empty (token budget spent).
        # No `openrouter/free`: it routes to those empty-reply models.
        "model": "meta/muse-ember-1.1:free",
        "fallbacks": "google/gemma-4-31b-it:free,google/gemma-4-26b-a4b-it:free,nvidia/nemotron-3-ultra-550b-a55b:free",
    },
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-5-mini", "fallbacks": ""},
    "anthropic": {"base_url": "https://api.anthropic.com/v1", "model": "claude-sonnet-5-5", "fallbacks": ""},
}


class LLMUnavailable(RuntimeError):
    """No key configured or the provider failed; callers must degrade gracefully."""


class EmptyReply(LLMUnavailable):
    """The model returned no content (e.g. a reasoning model spent the token budget). Try another model."""


class ModelFailed(LLMUnavailable):
    """This model could not serve the request (rate limit, provider error, timeout). Try another model."""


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
    budget_s: float = 120.0
    transport: httpx.BaseTransport | None = None  # injectable for tests
    calls: list[LLMCall] = field(default_factory=list)
    attempts: list[dict] = field(default_factory=list)  # every try: model, outcome, seconds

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
            budget_s=float(os.environ.get("LLM_BUDGET_S", "120")),
            transport=transport,
        )

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    # ---- low level -------------------------------------------------------
    def _http(self, timeout_s: float | None = None) -> httpx.Client:
        return httpx.Client(timeout=timeout_s or self.timeout_s, transport=self.transport)

    @property
    def model_chain(self) -> list[str]:
        return list(dict.fromkeys([self.model, *self.fallbacks]))

    def complete(self, system: str, user: str, max_tokens: int | None = None, model: str | None = None,
                 timeout_s: float | None = None) -> str:
        max_tokens = max_tokens or int(os.environ.get("LLM_MAX_TOKENS", "4000"))
        if not self.available:
            raise LLMUnavailable(f"LLM_API_KEY is not set for provider {self.provider}")
        t0 = time.monotonic()
        want = model or self.model
        try:
            if self.provider == "anthropic":
                text, usage, model = self._anthropic(system, user, max_tokens, want, timeout_s)
            else:
                text, usage, model = self._openai_compatible(system, user, max_tokens, want, timeout_s)
        except httpx.HTTPError as e:
            raise ModelFailed(f"{self.provider} request to {want} failed: {type(e).__name__} {e}") from e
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

    def _openai_compatible(self, system: str, user: str, max_tokens: int, model: str, timeout_s: float | None):
        body: dict = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens,
            "temperature": 0.2,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if self.provider == "openrouter":
            body["usage"] = {"include": True}
            # free routing can land on a reasoning model; keep its hidden reasoning short so the answer fits
            body["reasoning"] = {"effort": os.environ.get("LLM_REASONING_EFFORT", "low"), "exclude": True}
            headers["X-Title"] = "RedTag"
        with self._http(timeout_s) as c:
            r = c.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
        if r.status_code in (401, 403):
            raise LLMUnavailable(f"{self.provider} {r.status_code}: check LLM_API_KEY ({r.text[:200]})")
        if r.status_code >= 400:
            raise ModelFailed(f"{model}: {self.provider} {r.status_code}: {r.text[:300]}")
        data = r.json()
        if "error" in data:
            raise ModelFailed(f"{model}: {self.provider} error: {str(data['error'])[:300]}")
        choice = data["choices"][0]
        text = choice["message"].get("content") or ""
        if not text.strip():
            raise EmptyReply(f"empty content from {data.get('model')} (finish_reason={choice.get('finish_reason')})")
        return text, data.get("usage") or {}, data.get("model", model)

    def _anthropic(self, system: str, user: str, max_tokens: int, model: str, timeout_s: float | None):
        body = {
            "model": model,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "max_tokens": max_tokens,
        }
        headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}
        with self._http(timeout_s) as c:
            r = c.post(f"{self.base_url}/messages", json=body, headers=headers)
        if r.status_code in (401, 403):
            raise LLMUnavailable(f"anthropic {r.status_code}: check LLM_API_KEY ({r.text[:200]})")
        if r.status_code >= 400:
            raise ModelFailed(f"{model}: anthropic {r.status_code}: {r.text[:300]}")
        data = r.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        if not text.strip():
            raise EmptyReply(f"empty content from {model} (stop_reason={data.get('stop_reason')})")
        return text, data.get("usage") or {}, data.get("model", model)

    # ---- structured ------------------------------------------------------
    def complete_json(self, system: str, user: str, schema: type[T], retries: int = 1) -> T:
        """Ask for JSON matching `schema`, validated with Pydantic.

        Walks the model chain: a model that is rate-limited, errors, times out or replies empty is skipped at once;
        a model whose JSON is invalid gets `retries` more tries with the error fed back, then the next model is used.
        Stops when the overall budget runs out. Every attempt is recorded in `self.attempts`.
        """
        schema_json = json.dumps(schema.model_json_schema())
        sys_msg = (
            f"{system}\n\nRespond with ONE JSON object only, no prose, no markdown fences. "
            f"It must validate against this JSON Schema:\n{schema_json}"
        )
        deadline = time.monotonic() + self.budget_s
        last_err: Exception | None = None
        for model in self.model_chain:
            prompt = user
            for _ in range(retries + 1):
                left = deadline - time.monotonic()
                if left < 5:
                    raise LLMUnavailable(f"LLM did not return valid {schema.__name__} JSON within "
                                         f"{self.budget_s:.0f} s; last error: {last_err}")
                t0 = time.monotonic()
                outcome = "valid"
                try:
                    raw = self.complete(sys_msg, prompt, model=model, timeout_s=min(self.timeout_s, left))
                    return schema.model_validate(extract_json(raw))
                except (EmptyReply, ModelFailed) as e:
                    last_err, outcome = e, type(e).__name__
                    break  # this model cannot serve now: next model
                except (ValueError, ValidationError) as e:
                    last_err, outcome = e, "invalid_json"
                    prompt = (f"{user}\n\nYour previous answer was invalid ({str(e)[:400]}). "
                              "Return only the corrected JSON object.")
                finally:
                    self.attempts.append({"model": model, "outcome": outcome,
                                          "seconds": round(time.monotonic() - t0, 1),
                                          **({"error": str(last_err)[:160]} if outcome != "valid" else {})})
        raise LLMUnavailable(f"LLM did not return valid {schema.__name__} JSON from any of "
                             f"{len(self.model_chain)} models; last error: {last_err}")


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
