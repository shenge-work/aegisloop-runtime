"""Smoke-test an OpenAI-compatible relay without touching the runtime.

    LLM_API_KEY=sk-xxx .venv/bin/python scripts/check_provider.py --list
    LLM_API_KEY=sk-xxx .venv/bin/python scripts/check_provider.py --prompt "ping"

Exit code 0 means the relay answered. Nothing is written to disk.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from dotenv import load_dotenv

sys.path.insert(0, "src")

from aegisloop.core.providers import (  # noqa: E402
    DEFAULT_BENCHMARK_PROVIDER,
    provider_names,
    resolve_endpoint,
)
from aegisloop.infrastructure.models.openai_compat import (  # noqa: E402
    OpenAICompatibleProvider,
    ProviderError,
)


async def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Check an OpenAI-compatible endpoint")
    parser.add_argument(
        "--provider",
        default=os.getenv("LLM_PROVIDER") or DEFAULT_BENCHMARK_PROVIDER,
        choices=provider_names(),
        help="preset name; explicit LLM_BASE_URL / LLM_MODEL still win",
    )
    parser.add_argument("--base", default=os.getenv("LLM_BASE_URL"))
    parser.add_argument("--model", default=os.getenv("LLM_MODEL"))
    parser.add_argument("--proxy", default=os.getenv("LLM_PROXY"))
    parser.add_argument("--list", action="store_true", help="only list model ids")
    parser.add_argument("--prompt", default="Reply with the single word: pong")
    parser.add_argument("--grep", default="", help="filter model ids when listing")
    args = parser.parse_args()

    resolved = resolve_endpoint(args.provider, base_url=args.base, model=args.model)
    key = os.getenv("LLM_API_KEY") or os.getenv(resolved.api_key_env)
    # Some relays expose /models without authentication, so a model listing is
    # still useful before the key exists.
    if not key and not args.list:
        print(
            json.dumps(
                {
                    "ok": False,
                    "provider": resolved.provider,
                    "error": f"neither LLM_API_KEY nor {resolved.api_key_env} is set",
                },
                ensure_ascii=False,
            )
        )
        return 2

    provider = OpenAICompatibleProvider(
        base_url=resolved.base_url,
        api_key=key or "anonymous",
        model=resolved.model,
        proxy=args.proxy,
        max_retries=1,
        extra_body=resolved.extra_body,
    )
    try:
        if args.list:
            models = await provider.list_models()
            if args.grep:
                models = [m for m in models if args.grep in m]
            print(
                json.dumps(
                    {
                        "ok": True,
                        "provider": resolved.provider,
                        "base": resolved.base_url,
                        "count": len(models),
                        "models": models[:60],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        result = await provider.invoke({"goal": args.prompt, "step": 1})
        usage = result["usage"]
        details = usage.get("prompt_tokens_details") or {}
        cached = details.get("cached_tokens") if isinstance(details, dict) else None
        input_tokens = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
        cache_hit_rate = (
            round(int(cached) / input_tokens, 4)
            if cached is not None and input_tokens > 0
            else None
        )
        print(
            json.dumps(
                {
                    "ok": True,
                    "provider": resolved.provider,
                    "base": resolved.base_url,
                    "model": result["model"],
                    "latency_ms": result["latency_ms"],
                    "usage": usage,
                    "cache_hit_rate": cache_hit_rate,
                    "cached_input_tokens": cached,
                    "content": result["content"][:400],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    except ProviderError as exc:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": str(exc),
                    "status": exc.status,
                    "body": exc.body,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
