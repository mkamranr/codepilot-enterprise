"""OpenAI-compatible chat client (vLLM, Ollama-compatible gateways, OpenAI, ...).

* Structured output via JSON schema when the model profile supports it, otherwise JSON extraction.
* Pydantic validation with one repair round-trip.
* Exponential backoff on retryable failures and a per-provider circuit breaker.
"""

import asyncio
import json
import logging
import random
import re
import ssl
import time
from dataclasses import dataclass, field
from typing import Any, TypeVar

import httpx
import openai
from openai import AsyncOpenAI
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from app.core.exceptions import LLMProviderError

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

RETRYABLE = (openai.APITimeoutError, openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError)


@dataclass
class ProviderSpec:
    key: str  # provider id, used for the circuit breaker
    base_url: str
    api_key: str | None
    timeout_seconds: float
    verify_ssl: bool = True
    ca_cert_pem: str | None = None


@dataclass
class ModelParams:
    model: str
    temperature: float = 0.2
    top_p: float | None = None
    max_output_tokens: int = 4096
    supports_structured_output: bool = True
    timeout_seconds: float | None = None


@dataclass
class ChatResult:
    content: str
    parsed: Any
    tokens_input: int
    tokens_output: int
    model: str
    duration_ms: int
    attempts: int


@dataclass
class _Breaker:
    failures: int = 0
    opened_at: float | None = None


_BREAKERS: dict[str, _Breaker] = {}
BREAKER_THRESHOLD = 5
BREAKER_COOLDOWN = 30.0


def reset_circuit_breakers() -> None:
    _BREAKERS.clear()


@dataclass
class _Usage:
    prompt: int = 0
    completion: int = 0
    calls: list = field(default_factory=list)


def extract_json(text: str) -> Any:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start:end + 1])
        raise


class OpenAICompatibleClient:
    def __init__(self, spec: ProviderSpec) -> None:
        self.spec = spec
        verify: ssl.SSLContext | bool = spec.verify_ssl
        if spec.verify_ssl and spec.ca_cert_pem:
            ctx = ssl.create_default_context()
            ctx.load_verify_locations(cadata=spec.ca_cert_pem)
            verify = ctx
        self._http = httpx.AsyncClient(verify=verify, timeout=httpx.Timeout(spec.timeout_seconds, connect=10))
        self._client = AsyncOpenAI(base_url=spec.base_url.rstrip("/"), api_key=spec.api_key or "not-required",
                                   http_client=self._http, max_retries=0, timeout=spec.timeout_seconds)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()

    # ------------------------------------------------------------------ breaker
    def _check_breaker(self) -> None:
        b = _BREAKERS.get(self.spec.key)
        if b and b.opened_at and time.monotonic() - b.opened_at < BREAKER_COOLDOWN:
            raise LLMProviderError("AI provider is temporarily unavailable (circuit open).", code="llm_circuit_open",
                                   retryable=True)

    def _record(self, ok: bool) -> None:
        b = _BREAKERS.setdefault(self.spec.key, _Breaker())
        if ok:
            b.failures, b.opened_at = 0, None
        else:
            b.failures += 1
            if b.failures >= BREAKER_THRESHOLD:
                b.opened_at = time.monotonic()

    # ------------------------------------------------------------------ calls
    async def _create(self, params: ModelParams, messages: list[dict], response_format: dict | None,
                      max_retries: int, usage: _Usage) -> str:
        attempt = 0
        while True:
            attempt += 1
            self._check_breaker()
            kwargs: dict[str, Any] = {"model": params.model, "messages": messages,
                                      "temperature": params.temperature, "max_tokens": params.max_output_tokens}
            if params.top_p is not None:
                kwargs["top_p"] = params.top_p
            if response_format:
                kwargs["response_format"] = response_format
            if params.timeout_seconds:
                kwargs["timeout"] = params.timeout_seconds
            try:
                resp = await self._client.chat.completions.create(**kwargs)
            except RETRYABLE as exc:
                self._record(False)
                if attempt > max_retries:
                    raise LLMProviderError(f"AI provider request failed after {attempt} attempts: "
                                           f"{type(exc).__name__}", retryable=True) from exc
                await asyncio.sleep(min(20.0, 1.0 * 2 ** (attempt - 1)) + random.random() * 0.3)  # noqa: S311
                continue
            except openai.BadRequestError as exc:
                self._record(True)  # the server is healthy; the request was wrong
                raise LLMProviderError(f"AI provider rejected the request: {exc.message}"[:500],
                                       code="llm_bad_request") from exc
            except openai.APIStatusError as exc:
                self._record(False)
                raise LLMProviderError(f"AI provider returned HTTP {exc.status_code}", code="llm_http_error",
                                       retryable=exc.status_code >= 500) from exc
            self._record(True)
            if resp.usage:
                usage.prompt += resp.usage.prompt_tokens or 0
                usage.completion += resp.usage.completion_tokens or 0
            usage.calls.append(attempt)
            content = resp.choices[0].message.content if resp.choices else None
            if not content:
                raise LLMProviderError("AI provider returned an empty response.", code="llm_empty", retryable=True)
            return content

    async def complete_structured(self, params: ModelParams, messages: list[dict], schema: type[T], *,
                                  max_retries: int = 2) -> ChatResult:
        start = time.perf_counter()
        usage = _Usage()
        json_schema = schema.model_json_schema()
        if params.supports_structured_output:
            rf: dict | None = {"type": "json_schema",
                               "json_schema": {"name": schema.__name__, "schema": json_schema, "strict": False}}
            msgs = list(messages)
        else:
            rf = None
            msgs = list(messages) + [{"role": "system", "content": (
                "Respond with a single JSON object only, no prose, matching this JSON schema:\n"
                + json.dumps(json_schema))}]
        content = await self._create(params, msgs, rf, max_retries, usage)
        try:
            parsed = schema.model_validate(extract_json(content))
        except (json.JSONDecodeError, PydanticValidationError, ValueError) as first_error:
            # one repair round-trip with the validation error
            repair = msgs + [
                {"role": "assistant", "content": content[:20000]},
                {"role": "user", "content": "Your previous response was not valid for the required JSON schema. "
                                            f"Error: {str(first_error)[:2000]}\n"
                                            "Return the corrected JSON object only."},
            ]
            content = await self._create(params, repair, rf, max_retries, usage)
            try:
                parsed = schema.model_validate(extract_json(content))
            except (json.JSONDecodeError, PydanticValidationError, ValueError) as exc:
                raise LLMProviderError("The model did not return valid structured output.",
                                       code="llm_invalid_output", retryable=True,
                                       details={"error": str(exc)[:1000]}) from exc
        return ChatResult(content=content, parsed=parsed, tokens_input=usage.prompt, tokens_output=usage.completion,
                          model=params.model, duration_ms=int((time.perf_counter() - start) * 1000),
                          attempts=len(usage.calls))

    async def embed(self, model: str, texts: list[str], *, max_retries: int = 2) -> tuple[list[list[float]], int]:
        """Embeddings via the OpenAI-compatible ``/v1/embeddings`` endpoint (vLLM serves embedding models)."""
        attempt = 0
        while True:
            attempt += 1
            self._check_breaker()
            try:
                resp = await self._client.embeddings.create(model=model, input=texts)
            except RETRYABLE as exc:
                self._record(False)
                if attempt > max_retries:
                    raise LLMProviderError(f"Embedding request failed after {attempt} attempts: "
                                           f"{type(exc).__name__}", retryable=True) from exc
                await asyncio.sleep(min(20.0, 1.0 * 2 ** (attempt - 1)) + random.random() * 0.3)  # noqa: S311
                continue
            except openai.BadRequestError as exc:
                self._record(True)
                raise LLMProviderError(f"Embedding request rejected: {exc.message}"[:500],
                                       code="llm_bad_request") from exc
            except openai.APIStatusError as exc:
                self._record(False)
                raise LLMProviderError(f"Embedding endpoint returned HTTP {exc.status_code}", code="llm_http_error",
                                       retryable=exc.status_code >= 500) from exc
            self._record(True)
            vectors = [d.embedding for d in sorted(resp.data, key=lambda d: d.index)]
            if len(vectors) != len(texts) or not all(vectors):
                raise LLMProviderError("Embedding endpoint returned an unexpected number of vectors.",
                                       code="llm_invalid_output")
            return vectors, (resp.usage.prompt_tokens if resp.usage else 0) or 0

    async def list_models(self) -> list[str]:
        try:
            page = await self._client.models.list()
        except (openai.APIError, httpx.HTTPError) as exc:
            raise LLMProviderError(f"Could not list models: {type(exc).__name__}") from exc
        return sorted(m.id for m in page.data)

    async def test_connection(self, model: str | None = None) -> dict:
        start = time.perf_counter()
        result: dict[str, Any] = {"ok": False}
        try:
            models = await self.list_models()
            result.update(ok=True, models=models[:200])
        except LLMProviderError as exc:
            result["models_error"] = exc.message
        if model:
            try:
                resp = await self._client.chat.completions.create(
                    model=model, messages=[{"role": "user", "content": "Reply with: ok"}], max_tokens=5)
                result.update(ok=True, model_ok=True, model_reply=(resp.choices[0].message.content or "")[:50])
            except openai.APIError as exc:
                result.update(model_ok=False, model_error=type(exc).__name__)
        result["latency_ms"] = int((time.perf_counter() - start) * 1000)
        return result
