"""Sanitise event payloads before they enter the append-only log.

Why this lives in the domain layer: `task_events` is the single source of truth
and has no retention period. Once a tool output, an HTTP response or a model
reply smuggles a credential into a payload, it is permanent — replay, exports and
benchmark references all carry it. Redaction therefore has to happen *before*
the event is constructed, not on the read path.

Two rules keep replay honest:

1. The sanitised payload is what both the live run and the replay see, because
   `EventStore.append` returns the sanitised event. Rebuilding state from events
   can never disagree with the run that produced them.
2. Sanitising is deterministic and idempotent: the same input always yields the
   same bytes, and sanitising twice changes nothing. Truncation is recorded inline
   (`...[truncated: original N chars]`) so a shrunk payload is recognisable.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from typing import Any

REDACTED = "***REDACTED***"

# 256 KiB matches the payload ceiling the third-party reference uses: big enough
# for a full tool transcript, small enough that one event can never dominate a row.
DEFAULT_MAX_PAYLOAD_BYTES = 262_144
MAX_BYTES_ENV = ("EVENT_PAYLOAD_MAX_BYTES", "AEGISLOOP_EVENT_MAX_BYTES")
# Below this a "payload" is not worth keeping; a tiny ceiling would still work
# but rejecting nonsense early makes misconfiguration obvious.
MIN_MAX_PAYLOAD_BYTES = 1_024

_TRUNCATED = "...[truncated: original {amount} {unit}]"

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Private key blocks first: they span lines and would otherwise be half-matched.
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
            re.DOTALL,
        ),
        REDACTED,
    ),
    # Bare provider keys. `sk-` also covers `sk-ant-`, `sk-proj-` style prefixes.
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"), REDACTED),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), REDACTED),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{8,}"), REDACTED),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), REDACTED),
    (re.compile(r"\bLTAI[0-9A-Za-z]{12,}"), REDACTED),
    # `Authorization: Bearer <token>` keeps the scheme so the reader still knows
    # what was scrubbed.
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=\-]{8,}"), f"Bearer {REDACTED}"),
    # `OPENAI_API_KEY=...`, `SECRET_KEY: ...`, `"password": "..."`.
    (
        re.compile(
            r"(?i)\b([A-Z0-9_]{0,40}(?:API_KEY|APIKEY|SECRET|TOKEN|PASSWORD|PASSWD))"
            r"(\s*[:=]\s*)(\"?)(?!\*\*\*REDACTED\*\*\*)([^\s\"',;\n]{4,})\3"
        ),
        rf"\1\2\3{REDACTED}\3",
    ),
    # Connection strings: keep scheme and user, scrub the password.
    (
        re.compile(
            r"(?i)\b(postgres(?:ql)?(?:\+asyncpg)?|mysql|mongodb(?:\+srv)?|redis)"
            r"://([^\s:@/]+):(?!\*\*\*REDACTED\*\*\*)([^\s@/]+)@"
        ),
        rf"\1://\2:{REDACTED}@",
    ),
)


def payload_limit() -> int:
    """Ceiling for one serialised payload, overridable from the environment."""

    for name in MAX_BYTES_ENV:
        raw = os.environ.get(name)
        if raw:
            try:
                value = int(raw)
            except ValueError:
                continue
            if value >= MIN_MAX_PAYLOAD_BYTES:
                return value
    return DEFAULT_MAX_PAYLOAD_BYTES


def redact_text(text: str) -> tuple[str, int]:
    """Scrub credentials from one string; returns the text and how many rules fired."""

    hits = 0
    for pattern, replacement in _PATTERNS:
        text, count = pattern.subn(replacement, text)
        hits += count
    return text, hits


def redact_attribute(value: Any) -> Any:
    """Redact a value before it becomes a span attribute or audit free text.

    OTel attributes are primitives or homogeneous sequences, so strings are the
    only leaves that can carry a credential. Lists and tuples are copied, never
    mutated in place, because callers may still hold the original.
    """

    if isinstance(value, str):
        return redact_text(value)[0]
    if isinstance(value, (list, tuple)):
        return [redact_attribute(item) for item in value]
    return value


def set_redacted_attribute(span: Any, key: str, value: Any) -> None:
    span.set_attribute(key, redact_attribute(value))


def sanitize_event_payload(
    payload: Mapping[str, Any] | None,
    *,
    max_bytes: int | None = None,
) -> dict[str, Any]:
    """Return a redacted, size-bounded copy of an event payload.

    The structure (keys, list lengths, non-string values) is preserved; only
    string leaves are rewritten, so reducers keep seeing the fields they expect.
    """

    limit = max_bytes if max_bytes is not None else payload_limit()
    limit = max(limit, MIN_MAX_PAYLOAD_BYTES)
    scrubbed = _scrub(payload if payload is not None else {})
    if not isinstance(scrubbed, dict):
        scrubbed = {"value": scrubbed}
    return _truncate(scrubbed, limit)


def _scrub(node: Any) -> Any:
    if isinstance(node, str):
        return redact_text(node)[0]
    if isinstance(node, Mapping):
        return {key: _scrub(value) for key, value in node.items()}
    if isinstance(node, (list, tuple)):
        return [_scrub(value) for value in node]
    return node


def _json_size(node: Any) -> int:
    return len(_dumps(node).encode("utf-8"))


def _dumps(node: Any) -> str:
    return json.dumps(node, ensure_ascii=False, separators=(",", ":"), default=str)


def _truncate(payload: dict[str, Any], limit: int) -> dict[str, Any]:
    # Each pass shrinks the largest string leaf; halving-by-overflow converges in
    # a couple of passes for normal payloads, and the bound stops pathological ones.
    for _ in range(64):
        size = _json_size(payload)
        if size <= limit:
            return payload
        leaves = [(_json_size(value), path, value) for path, value in _string_leaves(payload)]
        if not leaves:
            break
        # Sort explicitly instead of `max`: paths mix str and int keys, and a
        # tie-break on the raw tuple would raise TypeError. repr() is stable.
        _, path, value = sorted(leaves, key=lambda item: (-item[0], repr(item[1])))[0]
        marker = _TRUNCATED.format(amount=len(value), unit="chars")
        keep = max(0, len(value) - (size - limit) - len(marker))
        _set_at(payload, path, value[:keep] + marker)
    # Nothing left to trim (numbers/booleans only) or still oversized: replace the
    # largest container rather than silently storing an over-limit row.
    if _json_size(payload) > limit:
        containers = [(_json_size(node), path, node) for path, node in _containers(payload)]
        if containers:
            _, path, node = sorted(containers, key=lambda item: (-item[0], repr(item[1])))[0]
            marker = _TRUNCATED.format(amount=_json_size(node), unit="bytes")
            if path:
                _set_at(payload, path, marker)
                return payload
            return {"_truncated": marker}
    return payload


def _string_leaves(node: Any, path: tuple[Any, ...] = ()):
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, Mapping):
        for key, value in node.items():
            yield from _string_leaves(value, path + (key,))
    elif isinstance(node, (list, tuple)):
        for index, value in enumerate(node):
            yield from _string_leaves(value, path + (index,))


def _containers(node: Any, path: tuple[Any, ...] = ()):
    if isinstance(node, (Mapping, list, tuple)) and node:
        yield path, node
        items = node.items() if isinstance(node, Mapping) else enumerate(node)
        for key, value in items:
            yield from _containers(value, path + (key,))


def _set_at(node: Any, path: tuple[Any, ...], value: Any) -> None:
    if not path:
        return
    target = node
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
