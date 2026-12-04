"""Bootstrap confidence intervals and per-configuration score/cost statistics.

Live runs and deterministic calibration runs are kept in separate tables: the
caller passes ``mode="live"`` or ``mode="calibration"``, and the two are never mixed
in one aggregation. Cost USD comes from the provider usage ``cost_micros`` already
converted to USD by the runner; this module never invents unit prices or applies a
self-computed tariff.

A configuration is one ``(model family, requested model, harness)`` cell. Per-cell
numbers: ``n`` (rows observed), ``success_tasks`` (COMPLETED count), ``scored``
(rows contributing a score), mean score, bootstrap 95% percentile CI, total cost
USD and token totals. Missing measurements stay ``None``; zero is a real value.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from typing import Any

DEFAULT_BOOTSTRAP_RESAMPLES = 10_000
DEFAULT_SEED = 20261204
DEFAULT_ALPHA = 0.05
VALID_MODES = ("live", "calibration")


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _status(record: dict[str, Any]) -> str:
    return str(record.get("status") or "FAILED").upper()


def _quota_blocked(record: dict[str, Any]) -> bool:
    return bool(record.get("quota_blocked")) or record.get("failure_kind") == "quota"


def _scored_score(record: dict[str, Any]) -> float | None:
    """A score enters the mean only for a non-quota COMPLETED/INCOMPLETE run."""

    if _status(record) not in {"COMPLETED", "INCOMPLETE"} or _quota_blocked(record):
        return None
    score = record.get("score")
    return None if score is None else float(score)


def bootstrap_ci(
    values: list[float],
    *,
    n_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    alpha: float = DEFAULT_ALPHA,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """Percentile bootstrap CI for the mean of ``values``.

    Returns the sample size, mean, CI bounds, resample count and the seed so the
    interval is reproducible. With fewer than two observations the bounds stay
    ``None``: a single run has no sampling spread to resample from.
    """

    observations = [float(v) for v in values]
    n = len(observations)
    result: dict[str, Any] = {
        "n": n,
        "mean": None,
        "ci_low": None,
        "ci_high": None,
        "resamples": n_resamples,
        "alpha": alpha,
        "seed": seed,
        "method": "bootstrap-percentile",
    }
    if n == 0:
        return result
    mean = sum(observations) / n
    result["mean"] = round(mean, 4)
    if n < 2:
        return result

    rng = random.Random(seed)
    boot_means: list[float] = []
    for _ in range(n_resamples):
        sample = [observations[rng.randrange(n)] for _ in range(n)]
        boot_means.append(sum(sample) / n)
    boot_means.sort()
    lower_idx = min(math.floor((alpha / 2) * n_resamples), n_resamples - 1)
    upper_idx = min(math.ceil((1 - alpha / 2) * n_resamples) - 1, n_resamples - 1)
    result["ci_low"] = round(boot_means[lower_idx], 4)
    result["ci_high"] = round(boot_means[upper_idx], 4)
    return result


def _config_key(record: dict[str, Any]) -> tuple[str, str, str, str]:
    return (
        str(record.get("family") or "unknown"),
        str(record.get("requested_model") or record.get("model") or "unknown"),
        str(record.get("resolved_model_version") or record.get("provider_response_model") or ""),
        str(record.get("harness_version") or "unknown"),
    )


def _token_total(record: dict[str, Any]) -> int | None:
    tokens = record.get("tokens")
    if not isinstance(tokens, dict):
        return None
    total = _number(tokens.get("total"))
    return None if total is None else int(total)


def configuration_rows(
    records: list[dict[str, Any]],
    *,
    mode: str,
    n_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    seed: int = DEFAULT_SEED,
) -> list[dict[str, Any]]:
    if mode not in VALID_MODES:
        raise ValueError(f"mode must be one of {VALID_MODES}, got {mode!r}")

    groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        groups[_config_key(record)].append(record)

    rows: list[dict[str, Any]] = []
    for (family, requested, resolved, harness), rows_in in sorted(groups.items()):
        statuses = [_status(row) for row in rows_in]
        scores = [score for row in rows_in if (score := _scored_score(row)) is not None]
        costs = [cost for row in rows_in if (cost := _number(row.get("cost_usd"))) is not None]
        tokens = [total for row in rows_in if (total := _token_total(row)) is not None]
        interval = bootstrap_ci(scores, n_resamples=n_resamples, seed=seed)
        rows.append(
            {
                "family": family,
                "requested_model": requested,
                "resolved_model_version": resolved or None,
                "harness_version": harness,
                "mode": mode,
                "n": len(rows_in),
                "success_tasks": statuses.count("COMPLETED"),
                "incomplete": statuses.count("INCOMPLETE"),
                "failed": statuses.count("FAILED"),
                "quota_blocked": sum(1 for row in rows_in if _quota_blocked(row)),
                "scored": len(scores),
                "mean_score": interval["mean"],
                "ci_low": interval["ci_low"],
                "ci_high": interval["ci_high"],
                "bootstrap": {
                    "resamples": n_resamples,
                    "seed": seed,
                    "alpha": DEFAULT_ALPHA,
                    "method": interval["method"],
                },
                "cost_usd": round(sum(costs), 8) if costs else None,
                "tokens_total": sum(tokens) if tokens else None,
                "run_ids": [row.get("run_id") for row in rows_in],
            }
        )
    return rows


def build_stats(
    records: list[dict[str, Any]],
    *,
    mode: str,
    dataset_version: str | None = None,
    n_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """Aggregate records into a stats payload, split strictly by ``mode``."""

    if mode not in VALID_MODES:
        raise ValueError(f"mode must be one of {VALID_MODES}, got {mode!r}")

    rows = configuration_rows(records, mode=mode, n_resamples=n_resamples, seed=seed)
    all_scores = [score for row in records if (score := _scored_score(row)) is not None]
    all_costs = [cost for row in records if (cost := _number(row.get("cost_usd"))) is not None]
    totals = {
        "runs": len(records),
        "scored": len(all_scores),
        "mean_score": round(sum(all_scores) / len(all_scores), 4) if all_scores else None,
        "cost_usd": round(sum(all_costs), 8) if all_costs else None,
        "quota_blocked": sum(1 for row in records if _quota_blocked(row)),
    }
    return {
        "schema_version": 1,
        "mode": mode,
        "dataset_version": dataset_version,
        "bootstrap": {
            "resamples": n_resamples,
            "seed": seed,
            "alpha": DEFAULT_ALPHA,
            "method": "bootstrap-percentile",
        },
        "totals": totals,
        "rows": rows,
    }
