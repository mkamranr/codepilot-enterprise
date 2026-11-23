"""OpenAI-compatible client (vLLM) through the real ``openai`` SDK with mocked HTTP."""

import json

import httpx
import pytest
import respx

from app.agents.base.schemas import ImplementationPlan
from app.core.exceptions import LLMProviderError
from app.modules.ai_providers import openai_compatible as oc
from app.modules.ai_providers.openai_compatible import ModelParams, OpenAICompatibleClient, ProviderSpec

BASE = "http://vllm.local:8000/v1"
PLAN = {"summary": "s", "steps": [{"step": 1, "description": "d"}]}


def completion(content: str) -> httpx.Response:
    return httpx.Response(200, json={"id": "c", "object": "chat.completion", "created": 0, "model": "m",
                                     "choices": [{"index": 0, "finish_reason": "stop",
                                                  "message": {"role": "assistant", "content": content}}],
                                     "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    oc.reset_circuit_breakers()

    async def no_sleep(_):
        return None

    monkeypatch.setattr(oc.asyncio, "sleep", no_sleep)
    yield
    oc.reset_circuit_breakers()


def client(key="p1") -> OpenAICompatibleClient:
    return OpenAICompatibleClient(ProviderSpec(key=key, base_url=BASE, api_key="k", timeout_seconds=5))


MSGS = [{"role": "user", "content": "plan"}]


@respx.mock
async def test_structured_output_uses_json_schema():
    route = respx.post(f"{BASE}/chat/completions").mock(return_value=completion(json.dumps(PLAN)))
    async with client() as c:
        res = await c.complete_structured(ModelParams(model="qwen"), MSGS, ImplementationPlan)
    body = json.loads(route.calls[0].request.content)
    assert body["response_format"]["type"] == "json_schema" and body["model"] == "qwen"
    assert route.calls[0].request.headers["authorization"] == "Bearer k"
    assert res.parsed.summary == "s" and res.tokens_input == 10 and res.attempts == 1


@respx.mock
async def test_json_mode_fallback_and_repair():
    route = respx.post(f"{BASE}/chat/completions").mock(side_effect=[
        completion("Sure! here it is: {\"summary\": \"s\", \"steps\": []}"),  # invalid: steps min 1
        completion("```json\n" + json.dumps(PLAN) + "\n```"),
    ])
    async with client() as c:
        res = await c.complete_structured(ModelParams(model="m", supports_structured_output=False), MSGS,
                                          ImplementationPlan)
    first = json.loads(route.calls[0].request.content)
    assert "response_format" not in first and "JSON schema" in first["messages"][-1]["content"]
    repair = json.loads(route.calls[1].request.content)
    assert "not valid" in repair["messages"][-1]["content"]
    assert res.parsed.steps[0].step == 1 and res.tokens_input == 20


@respx.mock
async def test_invalid_output_after_repair_raises():
    respx.post(f"{BASE}/chat/completions").mock(return_value=completion("not json at all"))
    async with client() as c:
        with pytest.raises(LLMProviderError) as exc:
            await c.complete_structured(ModelParams(model="m"), MSGS, ImplementationPlan)
    assert exc.value.code == "llm_invalid_output"


@respx.mock
async def test_retries_transient_errors_then_succeeds():
    route = respx.post(f"{BASE}/chat/completions").mock(side_effect=[
        httpx.Response(503, json={"error": "busy"}), completion(json.dumps(PLAN))])
    async with client() as c:
        res = await c.complete_structured(ModelParams(model="m"), MSGS, ImplementationPlan, max_retries=2)
    assert route.call_count == 2 and res.attempts == 1


@respx.mock
async def test_circuit_breaker_opens_after_repeated_failures():
    route = respx.post(f"{BASE}/chat/completions").mock(return_value=httpx.Response(503, json={"error": "down"}))
    async with client() as c:
        with pytest.raises(LLMProviderError):
            await c.complete_structured(ModelParams(model="m"), MSGS, ImplementationPlan, max_retries=10)
    calls = route.call_count
    assert calls == oc.BREAKER_THRESHOLD
    async with client() as c:
        with pytest.raises(LLMProviderError) as exc:
            await c.complete_structured(ModelParams(model="m"), MSGS, ImplementationPlan)
    assert exc.value.code == "llm_circuit_open" and route.call_count == calls
    async with client(key="other-provider") as c:  # breakers are per provider
        with pytest.raises(LLMProviderError) as exc:
            await c.complete_structured(ModelParams(model="m"), MSGS, ImplementationPlan, max_retries=0)
        assert exc.value.code != "llm_circuit_open"


@respx.mock
async def test_bad_request_is_not_retried():
    route = respx.post(f"{BASE}/chat/completions").mock(return_value=httpx.Response(400, json={
        "error": {"message": "context too long"}}))
    async with client() as c:
        with pytest.raises(LLMProviderError) as exc:
            await c.complete_structured(ModelParams(model="m"), MSGS, ImplementationPlan)
    assert exc.value.code == "llm_bad_request" and route.call_count == 1
