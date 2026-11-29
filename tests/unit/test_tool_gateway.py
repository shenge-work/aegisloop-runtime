from aegisloop.tools.gateway import build_idempotency_key, request_hash


def test_idempotency_key_is_stable_across_attempts() -> None:
    first = build_idempotency_key("tenant-a", "task-a", 3, "write_report")
    second = build_idempotency_key("tenant-a", "task-a", 3, "write_report")
    assert first == second == "tenant-a:task-a:3:write_report"


def test_request_hash_detects_payload_change() -> None:
    assert request_hash({"a": 1, "b": 2}) == request_hash({"b": 2, "a": 1})
    assert request_hash({"a": 1}) != request_hash({"a": 2})
