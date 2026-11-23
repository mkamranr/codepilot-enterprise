"""Smoke-test an OpenAI-compatible endpoint (vLLM) the way CodePilot's agents use it.

Checks: model listing, a plain chat completion, and structured output via `response_format=json_schema`
(which decides whether a model profile should have "supports structured output" enabled in
Administration -> AI & Agents -> Model profiles).

    cd backend
    uv run python ../scripts/development/llm_smoke.py --base-url http://vllm.internal:8000/v1 --model qwen2.5-coder-32b
    # API key, if your gateway needs one:  set LLM_API_KEY in the environment (never on the command line)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time

import httpx
from openai import AsyncOpenAI

SCHEMA = {
    "name": "smoke_plan",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["summary", "steps"],
        "properties": {
            "summary": {"type": "string"},
            "steps": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        },
    },
}


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", required=True, help="OpenAI-compatible base URL, usually ending in /v1")
    ap.add_argument("--model", help="model id (defaults to the first listed model)")
    ap.add_argument("--ca-bundle", help="PEM bundle for an internal CA")
    ap.add_argument("--insecure", action="store_true")
    ap.add_argument("--timeout", type=float, default=120)
    args = ap.parse_args()

    verify: bool | str = args.ca_bundle or not args.insecure
    client = AsyncOpenAI(base_url=args.base_url, api_key=os.environ.get("LLM_API_KEY") or "not-needed",
                         timeout=args.timeout, http_client=httpx.AsyncClient(verify=verify))
    ok = True

    try:
        models = [m.id async for m in client.models.list()]
        print(f"[ok]   /models: {', '.join(models) or '(none)'}")
    except Exception as exc:  # noqa: BLE001 - diagnostics script
        models = []
        print(f"[warn] /models failed ({exc.__class__.__name__}: {exc}); some gateways disable it")
    model = args.model or (models[0] if models else None)
    if not model:
        print("[fail] no model id: pass --model")
        return 1

    t = time.monotonic()
    try:
        r = await client.chat.completions.create(model=model, max_tokens=32, temperature=0, messages=[
            {"role": "user", "content": "Reply with the single word: ready"}])
        text = (r.choices[0].message.content or "").strip()
        usage = r.usage
        print(f"[ok]   chat completion in {time.monotonic() - t:.1f}s: {text!r} "
              f"(tokens in/out: {usage.prompt_tokens if usage else '?'}/{usage.completion_tokens if usage else '?'})")
    except Exception as exc:  # noqa: BLE001
        print(f"[fail] chat completion: {exc.__class__.__name__}: {exc}")
        return 1

    t = time.monotonic()
    try:
        r = await client.chat.completions.create(
            model=model, max_tokens=300, temperature=0,
            response_format={"type": "json_schema", "json_schema": SCHEMA},
            messages=[{"role": "system", "content": "You output JSON only."},
                      {"role": "user", "content": "Plan how to add input validation to a discount function."}])
        data = json.loads(r.choices[0].message.content or "")
        assert isinstance(data.get("summary"), str) and isinstance(data.get("steps"), list) and data["steps"]
        print(f"[ok]   structured output (json_schema) in {time.monotonic() - t:.1f}s "
              "-> enable 'supports structured output' on the model profile")
    except Exception as exc:  # noqa: BLE001
        ok = False
        print(f"[warn] structured output not usable ({exc.__class__.__name__}: {exc}). Leave 'supports structured "
              "output' off; CodePilot will use JSON mode with validation and one repair retry.")
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
