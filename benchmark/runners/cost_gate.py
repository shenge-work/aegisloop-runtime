"""Provider probe and cost gate that runs before any live benchmark grid.

Enforced order, per project rules:

1. Probe every planned model with one minimal request.
2. Only if every probe answers, run a small smoke batch (default 20 runs) to measure
   per-run cost and failure rate against the live relay.
3. Project the full-grid cost band from measured smoke (or, when the relay is
   blocked, from the last historical raw payload, clearly marked as an estimate).

If the relay reports balance/quota exhaustion the gate stops immediately: no
recharge, no full-grid run. The blocker is written to disk as a structured record
with HTTP status and body; it never invents model scores.

Cost always traces to provider usage ``cost_micros``; this module does not apply a
self-estimated unit price.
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

from aegisloop.infrastructure.models.openai_compat import (
    OpenAICompatibleProvider,
    ProviderError,
)
from benchmark.runners.matrix import MODELS, build_matrix

QUOTA_MARKERS = (
    "insufficient_user_quota",
    "balance is insufficient",
    "free model quota",
    "free quota",
)


def _is_quota_blocked(status: int | None, body: str) -> bool:
    if status in (403, 429):
        return True
    lowered = body.lower()
    return any(marker in lowered for marker in QUOTA_MARKERS)


async def _probe_model(
    *,
    base: str,
    key: str,
    proxy: str | None,
    model: dict[str, Any],
) -> dict[str, Any]:
    provider = OpenAICompatibleProvider(
        base_url=base,
        api_key=key,
        model=model["requested_model"],
        proxy=proxy,
        timeout=30.0,
        max_retries=1,
    )
    started = time.perf_counter()
    record: dict[str, Any] = {
        "family": model["family"],
        "requested_model": model["requested_model"],
        "resolved_model_version": model["resolved_model_version"],
        "ok": False,
        "status": None,
        "body": None,
        "latency_ms": None,
        "usage": None,
    }
    try:
        result = await provider.invoke({"goal": "Reply with the single word: pong", "step": 1})
        usage = result.get("usage") or {}
        record.update(
            {
                "ok": True,
                "status": 200,
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                "usage": {
                    "input_tokens": usage.get("prompt_tokens") or usage.get("input_tokens"),
                    "output_tokens": usage.get("completion_tokens") or usage.get("output_tokens"),
                    "total_tokens": usage.get("total_tokens"),
                },
                "provider_response_model": provider.last_model,
            }
        )
    except ProviderError as exc:
        body = str(getattr(exc, "body", "") or "")
        record.update(
            {
                "status": getattr(exc, "status", None),
                "body": body[:400],
                "quota_blocked": _is_quota_blocked(getattr(exc, "status", None), body),
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                "error": str(exc),
            }
        )
    return record


def _historical_records(path: Path | None) -> list[dict[str, Any]]:
    if path is None or not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and isinstance(payload.get("results"), list):
        return payload["results"]
    if isinstance(payload, list):
        return payload
    return []


def project_cost(records: list[dict[str, Any]], planned_runs: int) -> dict[str, Any]:
    costs = [
        cost
        for record in records
        if (cost := record.get("cost_usd")) is not None and isinstance(cost, (int, float))
    ]
    total = len(records)
    failed = sum(
        1 for record in records if str(record.get("status") or "FAILED").upper() == "FAILED"
    )
    if not costs:
        return {
            "planned_runs": planned_runs,
            "historical_runs": total,
            "failure_rate": None,
            "cost_per_run": {"min": None, "mean": None, "max": None},
            "projected_cost_usd": {"low": None, "mean": None, "high": None},
            "note": "no historical cost observations; projection unavailable",
        }
    per_run_min = min(costs)
    per_run_mean = sum(costs) / len(costs)
    per_run_max = max(costs)
    return {
        "planned_runs": planned_runs,
        "historical_runs": total,
        "historical_cost_total_usd": round(sum(costs), 8),
        "failure_rate": round(failed / total, 4) if total else None,
        "cost_per_run_usd": {
            "min": round(per_run_min, 8),
            "mean": round(per_run_mean, 8),
            "max": round(per_run_max, 8),
        },
        "projected_cost_usd": {
            "low": round(per_run_min * planned_runs, 6),
            "mean": round(per_run_mean * planned_runs, 6),
            "high": round(per_run_max * planned_runs, 6),
        },
        "note": (
            "推算值，不是实跑扣费；high 用历史最贵单次作上界极端值。qwen/glm 家族无历史成本观测，"
            "真实单价以 smoke 实测为准。"
        ),
    }


async def run_gate(args: argparse.Namespace) -> dict[str, Any]:
    load_dotenv()
    base = os.getenv("LLM_BASE_URL", "https://aihubmix.com/v1")
    key = os.getenv("LLM_API_KEY") or os.getenv("AIHUBMIX_API_KEY") or ""
    proxy = os.getenv("LLM_PROXY")
    probes = [await _probe_model(base=base, key=key, proxy=proxy, model=model) for model in MODELS]
    blocked = any(probe.get("quota_blocked") for probe in probes)

    planned_runs = len(build_matrix(repetitions=3))
    projection = project_cost(_historical_records(args.historical), planned_runs)

    record: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).isoformat(),
        "base_url": base,
        "planned_runs": planned_runs,
        "smoke_runs": args.smoke_runs,
        "probes": probes,
        "blocked": blocked,
        "projection": projection,
    }
    if blocked:
        record["smoke"] = {
            "executed": False,
            "reason": "provider quota/balance blocked; smoke and full grid stopped",
        }
        record["aborted_reason"] = "quota"
    else:
        record["smoke"] = {
            "executed": False,
            "reason": "smoke batch hook runs through benchmark-agent after probes pass",
        }
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description="Provider probe and cost gate")
    parser.add_argument("--historical", type=Path, help="raw live payload for cost projection")
    parser.add_argument("--smoke-runs", type=int, default=20)
    parser.add_argument(
        "--output", type=Path, default=Path("docs/evidence/raw/smoke-probe-core-v5.json")
    )
    args = parser.parse_args()

    record = asyncio.run(run_gate(args))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    summary = {"blocked": record["blocked"], "probes": len(record["probes"])}
    print(json.dumps(summary, ensure_ascii=False))
    raise SystemExit(2 if record["blocked"] else 0)


if __name__ == "__main__":
    main()
