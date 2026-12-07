"""Drive the full live benchmark grid across models, harnesses, cases and repeats.

This is the live counterpart of `execute.py`: one merged raw payload per grid run,
with a hard stop on quota exhaustion or consecutive failures so a broken relay cannot
burn through retries. Smoke validation (provider probes, sensitive cases) must pass
before this driver is released on the full plan.

Cost is recorded as free-quota consumption: the Bailian relay returns no cost field,
so `cost_usd` stays null and token totals are the only quota-consumption signal. No
unit price is invented here.

Usage:

    PYTHONPATH=src:. python -m benchmark.runners.live_grid --repeat 3
    PYTHONPATH=src:. python -m benchmark.runners.live_grid --cases research-multistep \
        --repeat 1 --out docs/evidence/raw/smoke-grid.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from aegisloop.core.providers import resolve_endpoint
from aegisloop.infrastructure.models.openai_compat import OpenAICompatibleProvider
from benchmark.cases.core import cases_for_version
from benchmark.runners.live_agent import run_case
from benchmark.runners.matrix import DATASET_VERSION, MODELS

DEFAULT_ABORT_AFTER_CONSECUTIVE_FAILURES = 3


def _provider_for(model: dict[str, Any], resolved) -> OpenAICompatibleProvider:
    params = model.get("parameters", {})
    return OpenAICompatibleProvider(
        base_url=resolved.base_url,
        api_key=os.environ.get("LLM_API_KEY") or os.environ[resolved.api_key_env] or "",
        model=model["requested_model"],
        proxy=os.getenv("LLM_PROXY"),
        timeout=120.0,
        max_retries=2,
        max_tokens=1200,
        temperature=params.get("temperature", 0.2),
        extra_body=dict(resolved.extra_body),
    )


async def run_grid(args: argparse.Namespace) -> dict[str, Any]:
    load_dotenv()
    resolved = resolve_endpoint(args.provider)
    wanted = {c.strip() for c in args.cases.split(",") if c.strip()}
    selected = [
        case for case in cases_for_version(args.dataset_version) if not wanted or case.id in wanted
    ]
    wanted_models = {m.strip() for m in args.models.split(",") if m.strip()}
    models = [m for m in MODELS if not wanted_models or m["requested_model"] in wanted_models]

    prior: list[dict[str, Any]] = []
    if args.merge and args.out.exists():
        prior = json.loads(args.out.read_text(encoding="utf-8")).get("results", [])
    done = {
        (
            record.get("requested_model"),
            record.get("harness_version"),
            record.get("case_id"),
            record.get("repeat_index", 1),
        )
        for record in prior
    }
    records: list[dict[str, Any]] = list(prior)
    aborted_reason: str | None = None
    stop_detail: str | None = None
    consecutive_failures = 0

    for model in models:
        provider = _provider_for(model, resolved)
        for harness in args.harnesses.split(","):
            for case in selected:
                for repeat_index in range(1, args.repeat + 1):
                    key = (model["requested_model"], harness, case.id, repeat_index)
                    if key in done:
                        continue
                    record = await run_case(
                        provider,
                        case,
                        harness,
                        f"agent-{case.id}-r{repeat_index}",
                        repeat_index=repeat_index,
                        dataset_version=args.dataset_version,
                    )
                    record["dataset_version"] = args.dataset_version
                    records.append(record)
                    print(
                        f"{model['requested_model']:22} {harness:15} r{repeat_index} "
                        f"{record['status']:9} {case.id:24} score={record['score']} "
                        f"{record['event_count']}ev {record['latency_ms']}ms",
                        flush=True,
                    )
                    infra_failure = bool(record.get("quota_blocked")) or record.get(
                        "failure_kind"
                    ) in {"provider"}
                    if record.get("quota_blocked"):
                        aborted_reason = "quota"
                        stop_detail = f"quota exhausted at {case.id} ({model['requested_model']})"
                        break
                    if infra_failure:
                        consecutive_failures += 1
                        if consecutive_failures >= args.abort_after:
                            aborted_reason = "consecutive_provider_failures"
                            stop_detail = (
                                f"{args.abort_after} consecutive provider failures at "
                                f"{case.id} ({model['requested_model']})"
                            )
                            break
                    else:
                        # Model-side misses (runtime hallucination, unavailable tool,
                        # incomplete) are scored outcomes, not a relay outage: keep going.
                        consecutive_failures = 0
                    if args.delay > 0:
                        await asyncio.sleep(args.delay)
                if aborted_reason:
                    break
            if aborted_reason:
                break
        if aborted_reason:
            break

    payload: dict[str, Any] = {
        "schema_version": 1,
        "dataset_version": args.dataset_version,
        "provider": resolved.provider,
        "base_url": resolved.base_url,
        "generated_at": datetime.now(UTC).isoformat(),
        "repeat": args.repeat,
        "planned_models": [m["requested_model"] for m in MODELS],
        "aborted_reason": aborted_reason,
        "stop_detail": stop_detail,
        "results": records,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the live benchmark grid")
    parser.add_argument("--provider", default=os.getenv("LLM_PROVIDER") or "bailian")
    parser.add_argument(
        "--models", default="", help="comma-separated requested models; empty = all"
    )
    parser.add_argument("--harnesses", default="h1-basic-v1,h2-enhanced-v1")
    parser.add_argument("--cases", default="")
    parser.add_argument(
        "--dataset-version", choices=("core-v5", "core-v6"), default=DATASET_VERSION
    )
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--delay", type=float, default=0.5)
    parser.add_argument("--abort-after", type=int, default=DEFAULT_ABORT_AFTER_CONSECUTIVE_FAILURES)
    parser.add_argument(
        "--merge", action="store_true", default=True, help="keep prior runs in --out"
    )
    parser.add_argument("--no-merge", dest="merge", action="store_false")
    parser.add_argument(
        "--out", type=Path, default=Path("docs/evidence/raw/matrix-live-core-v5.json")
    )
    args = parser.parse_args()

    payload = asyncio.run(run_grid(args))
    print(
        json.dumps(
            {
                "runs": len(payload["results"]),
                "aborted_reason": payload["aborted_reason"],
                "stop_detail": payload["stop_detail"],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
