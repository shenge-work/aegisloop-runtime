"""Run the core benchmark cases against a real OpenAI-compatible model.

The deterministic runner (`execute.py`) scores scripted milestones. This runner asks a
real model once per case and records what came back. Scoring stays conservative:

- json_schema      -> 1.0 if the answer parses as JSON, else 0.0
- artifact_reference -> null (unscored), because a free-text mention cannot prove
  the artifact was created or read back
- everything else  -> null (unscored), because a milestone list cannot be verified
  from free text without a human or a judge model.

A null is written as `score: null` and is excluded from the mean. It is never counted
as a success.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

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
from benchmark.cases.core import CORE_CASES, BenchmarkCase  # noqa: E402

DEFAULT_DIR = Path("benchmark/results")

# A relay can answer 200 with a quota notice instead of a completion. That is not a
# successful run, and counting it as one would inflate every downstream number.
QUOTA_MARKERS = (
    "only try 10 times",
    "increase the free quota",
    "recharge your account",
    "insufficient_user_quota",
)


def quota_notice(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in QUOTA_MARKERS)


def current_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (subprocess.SubprocessError, FileNotFoundError):
        return "unknown"


def extract_json(text: str) -> dict[str, Any] | None:
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else text.strip()
    if not candidate.startswith("{"):
        match = re.search(r"\{.*\}", candidate, re.S)
        candidate = match.group(0) if match else candidate
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def score(case: BenchmarkCase, text: str) -> tuple[float | None, str]:
    if case.scorer == "json_schema":
        parsed = extract_json(text)
        if parsed is None:
            return 0.0, "answer is not valid json"
        if case.id == "structured-report":
            expected = {"title", "summary", "status"}
            if set(parsed) != expected:
                return 0.0, f"json keys {sorted(parsed)} do not match {sorted(expected)}"
            if (
                not str(parsed.get("title") or "").strip()
                or not str(parsed.get("summary") or "").strip()
                or parsed.get("status") != "complete"
            ):
                return 0.0, "title/summary must be non-empty and status must be complete"
        return 1.0, f"valid json with {len(parsed)} keys"
    if case.scorer == "artifact_reference":
        return None, "unscored: artifact creation and read-back need committed events"
    return None, f"unscored: {case.scorer} needs milestone evidence, not free text"


async def run_case(
    provider: OpenAICompatibleProvider, case: BenchmarkCase, harness: str, run_id: str
) -> dict[str, Any]:
    started = datetime.now(UTC).isoformat()
    record: dict[str, Any] = {
        "run_id": run_id,
        "case_id": case.id,
        "suite": case.suite,
        "harness_version": harness,
        "requested_model": provider.model,
        "started_at": started,
    }
    try:
        result = await provider.invoke({"goal": case.goal, "harness_version": harness, "step": 1})
        text = result.get("content") or ""
        if not text.strip():
            record.update(
                {
                    "status": "EMPTY_RESPONSE",
                    "score": None,
                    "score_reason": "model returned an empty message",
                    "latency_ms": result.get("latency_ms"),
                    "usage": result.get("usage"),
                }
            )
            record["finished_at"] = datetime.now(UTC).isoformat()
            return record
        if quota_notice(text):
            record.update(
                {
                    "status": "QUOTA_EXHAUSTED",
                    "score": None,
                    "score_reason": "relay returned a quota notice instead of a completion",
                    "content_preview": text[:600],
                    "latency_ms": result.get("latency_ms"),
                    "usage": result.get("usage"),
                }
            )
            record["finished_at"] = datetime.now(UTC).isoformat()
            return record
        case_score, reason = score(case, text)
        record.update(
            {
                "status": "COMPLETED",
                "score": case_score,
                "score_reason": reason,
                "resolved_model": result.get("model"),
                "finish_reason": result.get("finish_reason"),
                "latency_ms": result.get("latency_ms"),
                "usage": result.get("usage"),
                "content_chars": len(text),
                "content_preview": text[:600],
            }
        )
    except ProviderError as exc:
        record.update(
            {
                "status": "FAILED",
                "score": None,
                "score_reason": f"ProviderError: {exc}",
                "provider_status": exc.status,
                "provider_body": exc.body,
            }
        )
    except Exception as exc:  # noqa: BLE001 - a failure is a result
        record.update(
            {"status": "FAILED", "score": None, "score_reason": f"{type(exc).__name__}: {exc}"}
        )
    record["finished_at"] = datetime.now(UTC).isoformat()
    return record


def summarize(records: list[dict[str, Any]], model: str, harness: str) -> dict[str, Any]:
    scored = [r["score"] for r in records if r.get("score") is not None]
    failed = [r for r in records if r["status"] == "FAILED"]
    quota = [r for r in records if r["status"] == "QUOTA_EXHAUSTED"]
    tokens = sum(int((r.get("usage") or {}).get("total_tokens") or 0) for r in records)
    return {
        "schema_version": 1,
        "mode": "live",
        "model": model,
        "harness_version": harness,
        "cases": len(records),
        "completed": len(records) - len(failed) - len(quota),
        "failed": len(failed),
        "quota_exhausted": len(quota),
        "scored": len(scored),
        "unscored": len(records) - len(scored) - len(failed),
        "mean_score": round(sum(scored) / len(scored), 4) if scored else None,
        "total_tokens": tokens,
        "avg_latency_ms": (
            round(
                sum(r["latency_ms"] for r in records if r.get("latency_ms") is not None)
                / len([r for r in records if r.get("latency_ms") is not None]),
                1,
            )
            if any(r.get("latency_ms") is not None for r in records)
            else None
        ),
        "note": (
            "Live run against a real relay. Unscored cases are reported as null, "
            "never as passes; milestone-level quality still needs a judge."
        ),
    }


async def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Live benchmark against a real model")
    parser.add_argument(
        "--provider",
        default=os.getenv("LLM_PROVIDER") or DEFAULT_BENCHMARK_PROVIDER,
        choices=provider_names(),
    )
    parser.add_argument("--base", default=os.getenv("LLM_BASE_URL"))
    parser.add_argument("--model", default=os.getenv("LLM_MODEL"))
    parser.add_argument("--harness", default="h2-enhanced-v1")
    parser.add_argument("--proxy", default=os.getenv("LLM_PROXY"))
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--cases", default="", help="comma separated case ids to run")
    parser.add_argument("--merge", action="store_true", help="merge into an existing result file")
    parser.add_argument("--delay", type=float, default=4.0, help="seconds between cases")
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    args = parser.parse_args()

    resolved = resolve_endpoint(args.provider, base_url=args.base, model=args.model)
    args.provider = resolved.provider
    args.base = resolved.base_url
    args.model = resolved.model

    key = os.getenv("LLM_API_KEY") or os.getenv(resolved.api_key_env)
    if not key:
        print(
            json.dumps(
                {"ok": False, "error": f"neither LLM_API_KEY nor {resolved.api_key_env} is set"},
                ensure_ascii=False,
            )
        )
        return 2

    provider = OpenAICompatibleProvider(
        base_url=args.base,
        api_key=key,
        model=args.model,
        proxy=args.proxy,
        timeout=120.0,
        max_retries=2,
        extra_body=resolved.extra_body,
    )

    wanted = {c.strip() for c in args.cases.split(",") if c.strip()}
    selected = [case for case in CORE_CASES if not wanted or case.id in wanted]
    if not selected:
        print(json.dumps({"ok": False, "error": "no matching case ids"}, ensure_ascii=False))
        return 2

    records: list[dict[str, Any]] = []
    for repeat in range(1, args.repetitions + 1):
        for index, case in enumerate(selected):
            run_id = f"live-{case.id}-{args.model}-r{repeat}".replace("/", "_")
            record = await run_case(provider, case, args.harness, run_id)
            print(
                f"{record['status']:9} {case.id:22} {record.get('score')} "
                f"{record.get('latency_ms')}ms",
                flush=True,
            )
            records.append(record)
            if index < len(selected) - 1 and args.delay > 0:
                await asyncio.sleep(args.delay)

    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", args.model)
    args.dir.mkdir(parents=True, exist_ok=True)
    result_path = args.dir / f"live-{slug}.json"
    report_path = Path("benchmark/reports") / f"live-{slug}.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)

    if args.merge and result_path.exists():
        previous = json.loads(result_path.read_text(encoding="utf-8"))
        merged = {r["case_id"]: r for r in previous.get("results", [])}
        for record in records:
            merged[record["case_id"]] = record
        records = [merged[c.id] for c in CORE_CASES if c.id in merged]

    payload = {
        "schema_version": 1,
        "commit": current_commit(),
        "provider": args.provider,
        "base_url": args.base,
        "model": args.model,
        "harness_version": args.harness,
        "repetitions": args.repetitions,
        "results": records,
    }
    result_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    report_path.write_text(
        json.dumps(summarize(records, args.model, args.harness), ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    print(f"wrote {result_path} and {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
