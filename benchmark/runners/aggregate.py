"""Aggregate benchmark runs into reproducible case × model × harness cells.

The unit of comparison is a cell, not a single run. A cell keeps n, status counts,
mean score, P50/P95 wall latency, tokens, cost and the raw run ids. Missing
measurements stay ``None``; zero is a real value and must not hide a missing one.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile; small samples return a real observation, not a fit."""

    if not values:
        return None
    if not 0 < p <= 100:
        raise ValueError("percentile must be in (0, 100]")
    ordered = sorted(values)
    rank = max(math.ceil(p / 100 * len(ordered)) - 1, 0)
    return round(ordered[min(rank, len(ordered) - 1)], 3)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _sum_optional(values: list[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    if not present:
        return None
    return round(sum(present), 6)


def _tokens_of(record: dict[str, Any]) -> dict[str, float | None]:
    raw = record.get("tokens")
    if not isinstance(raw, dict):
        return {"input": None, "output": None, "total": None}
    return {
        key: _number(raw.get(key) or raw.get(f"{key}_tokens"))
        for key in ("input", "output", "total")
    }


def _cost_of(record: dict[str, Any]) -> float | None:
    if "cost_usd" in record:
        return _number(record.get("cost_usd"))
    micros = _number(record.get("cost_micros"))
    return None if micros is None else round(micros / 1_000_000, 8)


def _status(record: dict[str, Any]) -> str:
    return str(record.get("status") or "FAILED").upper()


def _quota_blocked(record: dict[str, Any]) -> bool:
    return bool(record.get("quota_blocked")) or record.get("failure_kind") == "quota"


def _cache_of(record: dict[str, Any]) -> dict[str, float | int | None]:
    cached = _number(record.get("cached_input_tokens"))
    rate = _number(record.get("cache_hit_rate"))
    return {
        "cached_input_tokens": None if cached is None else int(cached),
        "hit_rate": rate,
    }


def _context_of(record: dict[str, Any]) -> dict[str, float | int | None]:
    prompt_chars = _number(record.get("prompt_chars"))
    window_chars = _number(record.get("context_window_chars"))
    occupancy = _number(record.get("context_occupancy"))
    return {
        "prompt_chars": None if prompt_chars is None else int(prompt_chars),
        "window_chars": None if window_chars is None else int(window_chars),
        "occupancy": occupancy,
    }


def _run_summary(record: dict[str, Any], result_path: str | None) -> dict[str, Any]:
    tokens = _tokens_of(record)
    return {
        "run_id": record.get("run_id"),
        "case_id": record.get("case_id"),
        "requested_model": record.get("requested_model") or record.get("model"),
        "harness_version": record.get("harness_version"),
        "repeat_index": record.get("repeat_index", 1),
        "status": _status(record),
        "score": record.get("score"),
        "quota_blocked": _quota_blocked(record),
        "failure_kind": record.get("failure_kind"),
        "latency_ms": _number(record.get("latency_ms")),
        "tokens": tokens,
        "cost_usd": _cost_of(record),
        "cache": _cache_of(record),
        "context": _context_of(record),
        "raw_result_path": result_path,
    }


def _probe(record: dict[str, Any] | None, result_path: str | None) -> dict[str, Any] | None:
    if record is None:
        return None
    summary = _run_summary(record, result_path)
    return {
        "run_id": summary["run_id"],
        "case_id": summary["case_id"],
        "status": summary["status"],
        "latency_ms": summary["latency_ms"],
        "tokens": summary["tokens"],
        "cost_usd": summary["cost_usd"],
        "cache": summary["cache"],
        "context": summary["context"],
    }


def _cell_cache_rate(rows: list[dict[str, Any]]) -> float | None:
    reporting = [row for row in rows if _number(row.get("cache_hit_rate")) is not None]
    if not reporting:
        return None
    cached = sum(_number(row.get("cached_input_tokens")) or 0.0 for row in reporting)
    inputs = sum((_tokens_of(row).get("input") or 0.0) for row in reporting)
    if inputs <= 0:
        return None
    return round(cached / inputs, 4)


def aggregate_cells(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        key = (
            str(record.get("case_id") or "unknown"),
            str(record.get("requested_model") or record.get("model") or "unknown"),
            str(record.get("harness_version") or "unknown"),
        )
        groups[key].append(record)

    cells: list[dict[str, Any]] = []
    for (case_id, model, harness), rows in sorted(groups.items()):
        statuses = [_status(row) for row in rows]
        scores = [
            float(row["score"])
            for row in rows
            if row.get("score") is not None
            and _status(row) in {"COMPLETED", "INCOMPLETE"}
            and not _quota_blocked(row)
        ]
        latencies = [value for row in rows if (value := _number(row.get("latency_ms"))) is not None]
        token_rows = [_tokens_of(row) for row in rows]
        costs = [_cost_of(row) for row in rows]
        failures = [
            str(row.get("failure_kind") or "unknown") for row in rows if _status(row) == "FAILED"
        ]
        failure_counts: dict[str, int] = defaultdict(int)
        for kind in failures:
            failure_counts[kind] += 1

        cells.append(
            {
                "case_id": case_id,
                "requested_model": model,
                "harness_version": harness,
                "n": len(rows),
                "completed": statuses.count("COMPLETED"),
                "incomplete": statuses.count("INCOMPLETE"),
                "failed": statuses.count("FAILED"),
                "scored": len(scores),
                "quota_blocked": sum(1 for row in rows if _quota_blocked(row)),
                "mean_score": round(sum(scores) / len(scores), 4) if scores else None,
                "p50_latency_ms": percentile(latencies, 50),
                "p95_latency_ms": percentile(latencies, 95),
                "tokens": {
                    key: _sum_optional([row[key] for row in token_rows])
                    for key in ("input", "output", "total")
                },
                "cost_usd": _sum_optional(costs),
                "cache_hit_rate": _cell_cache_rate(rows),
                "context_occupancy": max(
                    (
                        value
                        for row in rows
                        if (value := _number(row.get("context_occupancy"))) is not None
                    ),
                    default=None,
                ),
                "failure_kinds": dict(sorted(failure_counts.items())),
                "run_ids": [row.get("run_id") for row in rows],
            }
        )
    return cells


def build_report(
    payload: dict[str, Any],
    planned_total: int,
    *,
    result_path: str | None = None,
    note: str | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    results = payload.get("results") or []
    cells = aggregate_cells(results)
    statuses = [_status(result) for result in results]
    completed = statuses.count("COMPLETED")
    failed = statuses.count("FAILED")
    incomplete = statuses.count("INCOMPLETE")
    scores = [
        float(result["score"])
        for result in results
        if result.get("score") is not None
        and _status(result) in {"COMPLETED", "INCOMPLETE"}
        and not _quota_blocked(result)
    ]

    configurations: dict[str, list[float]] = defaultdict(list)
    for result in results:
        if _status(result) != "COMPLETED" or result.get("score") is None:
            continue
        model = result.get("requested_model") or result.get("model") or "unknown"
        harness = result.get("harness_version") or "unknown"
        configurations[f"{model}×{harness}"].append(float(result["score"]))

    return {
        "schema_version": 1,
        "generated_at": generated_at or datetime.now(UTC).isoformat(),
        "commit": payload.get("commit"),
        "harness_digest": payload.get("harness_digest"),
        "result_path": result_path,
        "runs_total": len(results),
        "planned_total": planned_total,
        "planned_unexecuted": max(planned_total - len(results), 0),
        "completed": completed,
        "incomplete": incomplete,
        "failed": failed,
        "quota_blocked": sum(1 for result in results if _quota_blocked(result)),
        "scored": len(scores),
        "success_rate": round(completed / len(results), 4) if results else 0.0,
        "mean_score": round(sum(scores) / len(scores), 4) if scores else None,
        "aborted_reason": payload.get("aborted_reason"),
        "by_configuration": {
            key: {"runs": len(values), "mean_score": round(sum(values) / len(values), 4)}
            for key, values in sorted(configurations.items())
        },
        "cells": cells,
        "runs": [_run_summary(result, result_path) for result in results],
        "probe": _probe(results[0] if results else None, result_path),
        "note": note
        or (
            "Each cell is case×model×harness. P50/P95 use nearest-rank on case wall "
            "latency. Tokens/cost are null when the provider returned no usage, never zero."
        ),
    }
