"""Minimal completion probe for Bailian model availability.

Sends one tiny completion per model and records the HTTP status, error code,
provider-resolved model id and latency in the same row schema used by
`docs/evidence/raw/family-probe-core-v5.json`. Rejected products keep their
original rows; already-callable models are upserted with a fresh measurement.

This probe records token usage as free-quota consumption only. Bailian returns
no cost field, so no unit price is invented and no USD figure is written here.

Usage:

    PYTHONPATH=src:. python -m benchmark.runners.family_probe \
        --models deepseek-v4.1-flash,deepseek-v4-pro,qwen4-max,kimi-k3,glm-5.2 \
        --out docs/evidence/raw/family-probe-core-v5.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from aegisloop.core.providers import resolve_endpoint
from aegisloop.infrastructure.models.openai_compat import (
    OpenAICompatibleProvider,
    ProviderError,
)

PROBE_PROMPT = "Reply with the single word: pong"


def _error_fields(body: str) -> tuple[str | None, str | None]:
    """Pull a machine-readable code and message out of a provider error body."""

    if not body:
        return None, None
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return None, body[:200]
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        code = error.get("code") or error.get("type")
        msg = error.get("message") or body[:200]
        return str(code) if code is not None else None, str(msg)[:200]
    if isinstance(data, dict) and data.get("code"):
        return str(data["code"]), str(data.get("message") or body[:200])[:200]
    return None, body[:200]


async def probe_one(
    resolved: Any,
    model_id: str,
    *,
    temperature: float | None,
) -> dict[str, Any]:
    provider = OpenAICompatibleProvider(
        base_url=resolved.base_url,
        api_key=os.environ.get("LLM_API_KEY") or os.environ[resolved.api_key_env] or "",
        model=model_id,
        proxy=os.getenv("LLM_PROXY"),
        timeout=30.0,
        max_retries=1,
        max_tokens=8,
        temperature=temperature,
        extra_body=dict(resolved.extra_body),
    )
    started = time.perf_counter()
    try:
        result = await provider.invoke({"goal": PROBE_PROMPT, "step": 1})
        usage = result.get("usage") or {}
        return {
            "model": model_id,
            "http": 200,
            "code": None,
            "msg": None,
            "resolved": result.get("model") or model_id,
            "ms": round((time.perf_counter() - started) * 1000, 1),
            "usage": {
                "input_tokens": int(usage.get("input_tokens") or 0),
                "output_tokens": int(usage.get("output_tokens") or 0),
                "total_tokens": int(usage.get("total_tokens") or 0),
            },
        }
    except ProviderError as exc:
        code, msg = _error_fields(exc.body)
        return {
            "model": model_id,
            "http": exc.status or 0,
            "code": code,
            "msg": msg,
            "resolved": None,
            "ms": round((time.perf_counter() - started) * 1000, 1),
            "usage": None,
        }


async def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Probe Bailian model availability")
    parser.add_argument("--provider", default=os.getenv("LLM_PROVIDER") or "bailian")
    parser.add_argument(
        "--models",
        default="deepseek-v4.1-flash,deepseek-v4-pro,qwen4-max,kimi-k3,glm-5.2",
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    resolved = resolve_endpoint(args.provider)
    model_ids = [m.strip() for m in args.models.split(",") if m.strip()]
    temperature_by_model = {"kimi-k3": None}

    new_rows = await asyncio.gather(
        *[
            probe_one(
                resolved,
                model_id,
                temperature=temperature_by_model.get(model_id, 0.2),
            )
            for model_id in model_ids
        ]
    )

    existing: dict[str, dict[str, Any]] = {}
    if args.out and args.out.exists():
        payload = json.loads(args.out.read_text(encoding="utf-8"))
        for row in payload.get("rows", []):
            existing[row["model"]] = row
    for row in new_rows:
        existing[row["model"]] = row

    rows = [existing[key] for key in sorted(existing)]
    output = {
        "base": resolved.base_url,
        "probed_at": datetime.now(UTC).isoformat(),
        "rows": rows,
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(output, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
    print(json.dumps({"probed": len(new_rows), "rows": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
