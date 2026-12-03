"""Normalize provider usage dicts to the runtime's accounting fields."""

from typing import Any


def normalize_usage(raw: Any) -> dict[str, int]:
    usage = raw if isinstance(raw, dict) else {}
    input_tokens = _int(usage.get("input_tokens", usage.get("prompt_tokens")))
    output_tokens = _int(usage.get("output_tokens", usage.get("completion_tokens")))
    total = _int(usage.get("total_tokens")) or input_tokens + output_tokens
    normalized = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total,
        "cost_micros": _int(usage.get("cost_micros")),
    }
    cached = _cached_tokens(usage)
    if cached is not None:
        # Only present when the provider actually reported prompt caching.
        # Missing stays missing so the report can say null instead of 0%.
        normalized["cached_input_tokens"] = cached
    return normalized


def _cached_tokens(usage: dict[str, Any]) -> int | None:
    for key in ("input_tokens_details", "prompt_tokens_details"):
        details = usage.get(key)
        if isinstance(details, dict) and "cached_tokens" in details:
            return _int(details.get("cached_tokens"))
    if "cached_tokens" in usage:
        return _int(usage.get("cached_tokens"))
    return None


def _int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0
