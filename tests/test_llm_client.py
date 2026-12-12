import json

import httpx
import pytest
from pydantic import BaseModel

from redtag.llm.client import LLMClient, LLMUnavailable, extract_json


class Fix(BaseModel):
    promotion: str
    field: str
    new_value: str


def _client(provider, handler, key="k"):
    c = LLMClient.from_env(transport=httpx.MockTransport(handler))
    c.provider, c.api_key = provider, key
    return c


def test_openrouter_free_default_and_parses_json(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_FALLBACK_MODELS", raising=False)
    seen = {}

    def handler(req: httpx.Request):
        seen["url"] = str(req.url)
        seen["body"] = json.loads(req.content)
        content = 'Sure:\n```json\n{"promotion":"P2","field":"rules[0].attribute","new_value":"item_total"}\n```'
        return httpx.Response(200, json={"model": "m", "choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 5, "completion_tokens": 7, "cost": 0}})

    c = LLMClient.from_env(transport=httpx.MockTransport(handler))
    c.api_key = "k"
    fix = c.complete_json("sys", "user", Fix)
    assert fix.new_value == "item_total"
    assert seen["url"].startswith("https://openrouter.ai/api/v1/chat/completions")
    assert seen["body"]["model"].endswith(":free") and "models" not in seen["body"]
    assert "openrouter/free" not in c.model_chain  # routes to empty-reply reasoning models
    assert c.calls[0].completion_tokens == 7


def test_retry_on_invalid_json(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    replies = iter(["not json", '{"promotion":"P2","field":"f","new_value":"v"}'])

    def handler(req):
        return httpx.Response(200, json={"choices": [{"message": {"content": next(replies)}}]})

    c = LLMClient.from_env(transport=httpx.MockTransport(handler))
    c.api_key = "k"
    assert c.complete_json("s", "u", Fix).field == "f"


def test_anthropic_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.delenv("LLM_MODEL", raising=False)

    def handler(req):
        assert req.headers["x-api-key"] == "k"
        assert json.loads(req.content)["model"] == "claude-sonnet-5-5"
        return httpx.Response(200, json={"content": [{"type": "text", "text": "hi"}], "usage": {"input_tokens": 1, "output_tokens": 1}})

    c = LLMClient.from_env(transport=httpx.MockTransport(handler))
    c.api_key = "k"
    assert c.complete("s", "u") == "hi"


def test_missing_key_is_unavailable(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("LLM_API_KEY", "")
    c = LLMClient.from_env()
    assert not c.available
    with pytest.raises(LLMUnavailable):
        c.complete("s", "u")


def test_extract_json_handles_braces_in_strings():
    assert extract_json('x {"a": "}{", "b": {"c": 1}} y') == {"a": "}{", "b": {"c": 1}}


def _chain_client(monkeypatch, handler, chain=("a:free", "b:free", "c:free")):
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("LLM_MODEL", chain[0])
    monkeypatch.setenv("LLM_FALLBACK_MODELS", ",".join(chain[1:]))
    c = LLMClient.from_env(transport=httpx.MockTransport(handler))
    c.api_key = "k"
    return c


GOOD = '{"promotion":"P2","field":"f","new_value":"v"}'


def test_walks_chain_past_rate_limit_and_empty_reply(monkeypatch):
    def handler(req):
        m = json.loads(req.content)["model"]
        if m == "a:free":
            return httpx.Response(429, json={"error": {"message": "rate limited upstream"}})
        if m == "b:free":
            return httpx.Response(200, json={"model": m, "choices": [{"message": {"content": ""}, "finish_reason": "length"}]})
        return httpx.Response(200, json={"model": m, "choices": [{"message": {"content": GOOD}}]})

    c = _chain_client(monkeypatch, handler)
    assert c.complete_json("s", "u", Fix).new_value == "v"
    assert [(a["model"], a["outcome"]) for a in c.attempts] == [
        ("a:free", "ModelFailed"), ("b:free", "EmptyReply"), ("c:free", "valid")]


def test_invalid_json_retries_same_model_then_moves_on(monkeypatch):
    def handler(req):
        m = json.loads(req.content)["model"]
        return httpx.Response(200, json={"model": m, "choices": [{"message": {"content": "nope" if m == "a:free" else GOOD}}]})

    c = _chain_client(monkeypatch, handler)
    assert c.complete_json("s", "u", Fix).field == "f"
    assert [a["model"] for a in c.attempts] == ["a:free", "a:free", "b:free"]


def test_all_models_fail_raises_unavailable(monkeypatch):
    c = _chain_client(monkeypatch, lambda req: httpx.Response(503, text="down"))
    with pytest.raises(LLMUnavailable, match="any of 3 models"):
        c.complete_json("s", "u", Fix)
    assert len(c.attempts) == 3


def test_bad_key_stops_immediately(monkeypatch):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(401, text="no auth")

    c = _chain_client(monkeypatch, handler)
    with pytest.raises(LLMUnavailable, match="LLM_API_KEY"):
        c.complete_json("s", "u", Fix)
    assert len(calls) == 1
