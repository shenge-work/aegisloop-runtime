"""Audit free text is redacted before it is hashed, so the chain stays honest."""

from aegisloop.domain.audit import (
    AuditEntry,
    audit_entry_hash,
    sanitize_audit_entry,
)
from aegisloop.domain.redaction import REDACTED
from aegisloop.infrastructure.persistence.governance import InMemoryAuditStore


def _entry(reason: str) -> AuditEntry:
    return AuditEntry(
        tenant_id="tenant-a",
        user_id="user-a",
        actor_subject="tenant-a/user-a",
        action="tool:call",
        resource_type="tool",
        resource_id="write_report",
        decision="deny",
        reason=reason,
        policy_version="test",
        trace_id="trace-1",
    )


def test_sanitize_audit_entry_only_changes_a_dirty_reason() -> None:
    clean = _entry("separation of duties")
    assert sanitize_audit_entry(clean) is clean

    dirty = _entry("denied OPENAI_API_KEY=sk-abcdefgh12345678")
    sanitized = sanitize_audit_entry(dirty)
    assert "sk-abcdefgh12345678" not in sanitized.reason
    assert "OPENAI_API_KEY=" in sanitized.reason
    assert REDACTED in sanitized.reason


async def test_store_hashes_the_redacted_reason() -> None:
    store = InMemoryAuditStore()
    sealed = await store.append(
        _entry("denied Bearer abcdefgh12345678 and password: hunter2-secret")
    )

    assert "abcdefgh12345678" not in sealed.reason
    assert "hunter2-secret" not in sealed.reason
    assert sealed.reason.startswith("denied Bearer ***REDACTED***")
    assert sealed.entry_hash == audit_entry_hash(sealed.prev_hash, sealed)

    verification = await store.verify_chain("tenant-a")
    assert verification.ok
    assert verification.checked == 1
