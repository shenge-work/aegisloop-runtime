"""Append-only, hash-chained audit entries.

Denials are recorded with the same weight as grants. Each tenant keeps its own
chain: `entry_hash = sha256(prev_hash | canonical(entry))`, and the first entry
links to a genesis hash of 64 zeros.

The chain does not make history immutable by itself; it makes tampering *detectable*
by anyone holding the expected head. That is the difference between "we wrote a log"
and "you can verify us".
"""

import json
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

from aegisloop.domain.redaction import redact_text

GENESIS_HASH = "0" * 64


@dataclass(slots=True, frozen=True)
class AuditEntry:
    tenant_id: str
    user_id: str
    actor_subject: str
    action: str
    resource_type: str
    resource_id: str
    decision: str
    policy_version: str
    trace_id: str
    reason: str = ""
    id: str = field(default_factory=lambda: str(uuid4()))
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    chain_seq: int = 0
    prev_hash: str = ""
    entry_hash: str = ""

    @property
    def chained(self) -> bool:
        return self.chain_seq > 0 and bool(self.entry_hash)


@dataclass(frozen=True, slots=True)
class AuditChainVerification:
    tenant_id: str
    checked: int
    ok: bool
    broken_at_seq: int | None = None
    reason: str = ""
    unchained_entries: int = 0


def _created_at_token(entry: AuditEntry) -> str:
    return entry.created_at.astimezone(UTC).isoformat(timespec="microseconds")


def sanitize_audit_entry(entry: AuditEntry) -> AuditEntry:
    """Redact the free-text reason before the entry is hashed and stored.

    The hash is computed over the sanitised entry, so verification still proves
    the stored reason is the one that was written. A clean reason keeps object
    identity, which makes the fast path allocation-free.
    """

    reason, hits = redact_text(entry.reason)
    return replace(entry, reason=reason) if hits else entry


def canonical_audit_body(entry: AuditEntry) -> str:
    """Stable JSON body. Derived chain fields are deliberately excluded."""

    payload = {
        "tenant_id": entry.tenant_id,
        "user_id": entry.user_id,
        "actor_subject": entry.actor_subject,
        "action": entry.action,
        "resource_type": entry.resource_type,
        "resource_id": entry.resource_id,
        "decision": entry.decision,
        "policy_version": entry.policy_version,
        "trace_id": entry.trace_id,
        "reason": entry.reason,
        "created_at": _created_at_token(entry),
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def audit_entry_hash(prev_hash: str, entry: AuditEntry) -> str:
    body = f"{prev_hash}|{canonical_audit_body(entry)}"
    return sha256(body.encode("utf-8")).hexdigest()


def seal_audit_entry(entry: AuditEntry, *, chain_seq: int, prev_hash: str) -> AuditEntry:
    sealed = replace(entry, chain_seq=chain_seq, prev_hash=prev_hash, entry_hash="")
    return replace(sealed, entry_hash=audit_entry_hash(prev_hash, sealed))


def verify_entries(tenant_id: str, entries: list[AuditEntry]) -> AuditChainVerification:
    """Recompute a tenant chain. Unchained legacy rows are reported, not hidden."""

    unchained = sum(1 for entry in entries if not entry.chained)
    chained = sorted((entry for entry in entries if entry.chained), key=lambda e: e.chain_seq)
    expected_prev = GENESIS_HASH
    checked = 0
    for entry in chained:
        checked += 1
        if entry.prev_hash != expected_prev:
            return AuditChainVerification(
                tenant_id=tenant_id,
                checked=checked,
                ok=False,
                broken_at_seq=entry.chain_seq,
                reason="prev_hash does not match the previous entry",
                unchained_entries=unchained,
            )
        recomputed = audit_entry_hash(entry.prev_hash, entry)
        if recomputed != entry.entry_hash:
            return AuditChainVerification(
                tenant_id=tenant_id,
                checked=checked,
                ok=False,
                broken_at_seq=entry.chain_seq,
                reason="entry_hash does not match its content",
                unchained_entries=unchained,
            )
        expected_prev = entry.entry_hash
    return AuditChainVerification(
        tenant_id=tenant_id,
        checked=checked,
        ok=True,
        unchained_entries=unchained,
    )


__all__ = [
    "GENESIS_HASH",
    "AuditChainVerification",
    "AuditEntry",
    "audit_entry_hash",
    "canonical_audit_body",
    "sanitize_audit_entry",
    "seal_audit_entry",
    "verify_entries",
]
