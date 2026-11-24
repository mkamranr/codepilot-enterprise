"""Chunking, file facts/roles, dependency resolution and the embeddings client."""

import httpx
import pytest
import respx

from app.core.exceptions import LLMProviderError
from app.modules.ai_providers.openai_compatible import OpenAICompatibleClient, ProviderSpec
from app.modules.repository_intelligence.analysis import DependencyResolver, classify, extract_facts
from app.modules.repository_intelligence.chunker import chunk_file, search_text, split_identifier
from app.modules.repository_intelligence.file_scanner import ScannedFile
from app.modules.repository_intelligence.symbol_extractor import extract

PY = '''import os
from typing import Any

LIMIT = 10


def validate_token(token: str) -> bool:
    return bool(token)


class TokenService:
    def __init__(self, secret):
        self.secret = secret

    def issue(self, user):
        return f"{user}:{self.secret}"


def helper():
    return LIMIT
'''


def test_chunks_follow_symbol_boundaries():
    symbols, _ = extract(PY, "python")
    chunks = chunk_file(PY, symbols, max_lines=120, overlap=10)
    kinds = [(c.chunk_type, c.symbol_name) for c in chunks]
    assert kinds == [("module", None), ("function", "validate_token"), ("class", "TokenService"),
                     ("function", "helper")]
    fn = chunks[1]
    assert fn.content.startswith("def validate_token") and (fn.start_line, fn.end_line) == (7, 8)
    # chunks cover every non-blank line exactly in order
    assert all(a.end_line < b.start_line for a, b in zip(chunks, chunks[1:], strict=False))


def test_large_class_is_split_into_methods():
    symbols, _ = extract(PY, "python")
    chunks = chunk_file(PY, symbols, max_lines=4, overlap=0)
    methods = [c.symbol_name for c in chunks if c.chunk_type == "method"]
    assert methods == ["TokenService.__init__", "TokenService.issue"]
    assert any(c.chunk_type == "class" and c.content.startswith("class TokenService") for c in chunks)


def test_text_windows_overlap_and_terminate():
    text = "\n".join(f"line {i}" for i in range(1, 251))
    chunks = chunk_file(text, [], max_lines=100, overlap=10)
    assert [(c.start_line, c.end_line) for c in chunks] == [(1, 100), (91, 190), (181, 250)]
    assert all(c.chunk_type == "section" for c in chunks)
    # pathological settings still terminate
    assert chunk_file(text, [], max_lines=20, overlap=200)[-1].end_line == 250


def test_oversized_lines_are_capped():
    content = "\n".join("x" * 5000 for _ in range(10))
    chunks = chunk_file(content, [], max_lines=100, overlap=0)
    assert all(len(c.content) <= 6000 for c in chunks)
    assert chunks[-1].end_line == 10


def test_identifier_splitting_for_full_text():
    assert split_identifier("validateTokenHTTPRequest") == ["validate", "token", "http", "request"]
    assert split_identifier("apply_discount") == ["apply", "discount"]
    text = search_text("billing/discounts.py", "apply_discount", "def applyDiscount(): pass")
    assert "billing" in text and "discounts" in text and "apply discount" in text


def test_facts_and_roles():
    api = extract_facts('@router.post("/invoices/{id}/discount")\ndef d(): ...\n@app.get("/health")\n')
    assert [(e["method"], e["path"], e["line"]) for e in api["endpoints"]] == [
        ("POST", "/invoices/{id}/discount", 1), ("GET", "/health", 3)]
    assert extract_facts("router.get('/users/:id', handler)")["endpoints"][0]["path"] == "/users/:id"
    spring = extract_facts('@GetMapping("/orders")\npublic List<Order> all() {}')
    assert spring["endpoints"][0]["method"] == "GET"
    models = extract_facts("class Invoice(Base):\n    __tablename__ = 'invoices'\n")
    assert models["models"][0]["name"] == "Invoice"

    def f(path, lang=None, test=False, manifest=False):
        return ScannedFile(path, lang, 10, test, manifest)

    assert classify(f("tests/test_x.py", "python", test=True), {}) == "test"
    assert classify(f("app/api.py", "python"), api) == "api"
    assert classify(f("app/models.py", "python"), models) == "model"
    assert classify(f("README.md", "markdown"), {}) == "docs"
    assert classify(f("pyproject.toml", "toml", manifest=True), {}) == "config"
    assert classify(f("Dockerfile"), {}) == "build"
    assert classify(f("app/service.py", "python"), {}) == "source"


def test_dependency_resolution():
    paths = ["billing/__init__.py", "billing/discounts.py", "billing/api.py", "src/app/main.ts", "src/app/util.ts",
             "src/components/Button/index.tsx", "src/main/java/com/acme/Order.java", "cmd/server/main.go",
             "internal/store/db.go"]
    r = DependencyResolver(paths, {"go.mod": "module github.com/acme/shop\n"})
    assert r.resolve("billing/api.py", "python", ["from billing.discounts import apply_discount", "import os"]) == [
        ("billing.discounts", "billing/discounts.py"), ("os", None)]
    assert r.resolve("billing/api.py", "python", ["from .discounts import apply_discount"]) == [
        (".discounts", "billing/discounts.py")]
    assert r.resolve("billing/api.py", "python", ["from . import discounts"]) == [(".", "billing/__init__.py")]
    assert r.resolve("src/app/main.ts", "typescript", [
        "import { x } from './util'", "import Button from '@/components/Button'", "import React from 'react'"]) == [
        ("./util", "src/app/util.ts"), ("@/components/Button", "src/components/Button/index.tsx"), ("react", None)]
    assert r.resolve("X.java", "java", ["import com.acme.Order;"]) == [
        ("com.acme.Order", "src/main/java/com/acme/Order.java")]
    assert r.resolve("cmd/server/main.go", "go", ['"github.com/acme/shop/internal/store"', '"fmt"']) == [
        ("github.com/acme/shop/internal/store", "internal/store/db.go"), ("fmt", None)]


@respx.mock
async def test_embeddings_client():
    spec = ProviderSpec(key="emb", base_url="http://vllm.test/v1", api_key=None, timeout_seconds=10, verify_ssl=True)
    route = respx.post("http://vllm.test/v1/embeddings").mock(return_value=httpx.Response(200, json={
        "object": "list", "model": "bge", "usage": {"prompt_tokens": 7, "total_tokens": 7},
        "data": [{"object": "embedding", "index": 1, "embedding": [0.0, 1.0]},
                 {"object": "embedding", "index": 0, "embedding": [1.0, 0.0]}]}))
    async with OpenAICompatibleClient(spec) as client:
        vectors, tokens = await client.embed("bge", ["a", "b"])
    assert vectors == [[1.0, 0.0], [0.0, 1.0]] and tokens == 7  # re-ordered by index
    assert route.calls.last.request.read().decode().count('"input"') == 1

    respx.post("http://vllm.test/v1/embeddings").mock(return_value=httpx.Response(400, json={"error": {
        "message": "model does not support embeddings"}}))
    async with OpenAICompatibleClient(spec) as client:
        with pytest.raises(LLMProviderError) as exc:
            await client.embed("chat-model", ["a"])
    assert exc.value.code == "llm_bad_request"
