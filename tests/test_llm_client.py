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


def test_openrouter_sends_fallbacks_and_parses_json(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.delenv("LLM_MODEL", raising=False)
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
    assert seen["body"]["models"][0].endswith(":free")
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
