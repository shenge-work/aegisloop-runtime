"""Event payloads are scrubbed before they reach the append-only log."""

import json

import pytest

from aegisloop.domain.enums import EventType
from aegisloop.domain.redaction import (
    DEFAULT_MAX_PAYLOAD_BYTES,
    MIN_MAX_PAYLOAD_BYTES,
    REDACTED,
    payload_limit,
    redact_text,
    sanitize_event_payload,
)
from aegisloop.infrastructure.persistence.in_memory import InMemoryEventStore


@pytest.mark.parametrize(
    "raw",
    [
        "token sk-abcdefgh12345678 leaked",
        "Authorization: Bearer abcdefgh12345678",
        'OPENAI_API_KEY="abcd1234efgh"',
        "SOME_SECRET=abcd1234",
        "password=hunter2",
        "postgresql+asyncpg://postgres:secretp@db.internal/aegisloop",
        "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        "xoxb-1234567890-abcdefgh",
        "AKIAABCDEFGHIJKLMNOP",
        "LTAI5tAbCdEfGhIjKlMnOp",
        "-----BEGIN RSA PRIVATE KEY-----\nMIIEabc\n-----END RSA PRIVATE KEY-----",
    ],
)
def test_credentials_are_redacted(raw: str) -> None:
    cleaned, hits = redact_text(raw)
    assert hits == 1
    assert REDACTED in cleaned
    assert "hunter2" not in cleaned


def test_plain_text_is_left_alone() -> None:
    text = "the task goal is to summarise a quarterly report"
    assert redact_text(text) == (text, 0)


@pytest.mark.parametrize(
    "raw",
    ["sk-abcdefgh12345678", "Bearer abcdefgh12345678", "password=hunter2"],
)
def test_redaction_is_idempotent(raw: str) -> None:
    once, _ = redact_text(raw)
    twice, hits = redact_text(once)
    assert twice == once
    assert hits == 0


def test_nested_payload_keeps_shape() -> None:
    payload = {
        "tool": "http.get",
        "args": {"headers": {"Authorization": "Bearer abcdefgh12345678"}},
        "count": 2,
        "ok": True,
        "empty": None,
        "items": [{"body": "sk-abcdefgh12345678"}],
    }
    cleaned = sanitize_event_payload(payload)
    assert cleaned["tool"] == "http.get"
    assert cleaned["args"]["headers"]["Authorization"] == f"Bearer {REDACTED}"
    assert cleaned["items"] == [{"body": REDACTED}]
    assert (cleaned["count"], cleaned["ok"], cleaned["empty"]) == (2, True, None)
    assert set(cleaned) == set(payload)


def test_payload_below_limit_is_byte_identical() -> None:
    payload = {"goal": "small", "result": "plain text"}
    assert sanitize_event_payload(payload) == payload


def test_oversized_payload_is_truncated_and_marked() -> None:
    payload = {"goal": "big", "output": "x" * 400_000}
    cleaned = sanitize_event_payload(payload, max_bytes=65536)
    size = len(json.dumps(cleaned, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    assert size <= 65536
    assert cleaned["output"].endswith("...[truncated: original 400000 chars]")
    assert cleaned["goal"] == "big"


def test_truncation_is_idempotent() -> None:
    payload = {"outer": {"inner": "y" * 300_000}, "leaf": "z" * 300_000}
    once = sanitize_event_payload(payload, max_bytes=65536)
    twice = sanitize_event_payload(once, max_bytes=65536)
    assert twice == once


def test_empty_payload_stays_empty() -> None:
    assert sanitize_event_payload({}) == {}
    assert sanitize_event_payload(None) == {}


def test_payload_limit_reads_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVENT_PAYLOAD_MAX_BYTES", "4096")
    assert payload_limit() == 4096
    monkeypatch.setenv("EVENT_PAYLOAD_MAX_BYTES", "10")
    assert payload_limit() == DEFAULT_MAX_PAYLOAD_BYTES
    monkeypatch.setenv("EVENT_PAYLOAD_MAX_BYTES", "not-a-number")
    assert payload_limit() == DEFAULT_MAX_PAYLOAD_BYTES


async def test_store_returns_the_scrubbed_event_it_persisted() -> None:
    store = InMemoryEventStore()
    event = await store.append(
        "task-secret",
        0,
        EventType.TOOL_RESULT_COMMITTED,
        {"call": "http.get", "result": "sk-abcdefgh12345678"},
    )
    stored = [item async for item in store.stream_after("task-secret", 0)]
    assert event.payload["result"] == REDACTED
    assert stored[0].payload == event.payload


async def test_store_honours_a_custom_ceiling() -> None:
    store = InMemoryEventStore(max_payload_bytes=MIN_MAX_PAYLOAD_BYTES)
    event = await store.append(
        "task-big", 0, EventType.TOOL_RESULT_COMMITTED, {"result": "q" * 20_000}
    )
    size = len(json.dumps(event.payload, ensure_ascii=False, separators=(",", ":")).encode())
    assert size <= MIN_MAX_PAYLOAD_BYTES
    assert "truncated" in event.payload["result"]
