"""Audit chain: append, verify, and detect tampering."""

from dataclasses import replace

import pytest

from aegisloop.domain.audit import GENESIS_HASH, AuditEntry, verify_entries
from aegisloop.infrastructure.persistence.governance import InMemoryAuditStore


def entry(action: str = "task.create", tenant: str = "tenant-a") -> AuditEntry:
    return AuditEntry(
        tenant_id=tenant,
        user_id="user-a",
        actor_subject="subject-a",
        action=action,
        resource_type="task",
        resource_id="task-1",
        decision="allow",
        policy_version="v1",
        trace_id="trace-1",
    )


async def test_chain_links_each_entry_to_the_previous_hash() -> None:
    store = InMemoryAuditStore()
    first = await store.append(entry("task.create"))
    second = await store.append(entry("tool.call"))
    third = await store.append(entry("approval.decide"))

    assert first.chain_seq == 1
    assert first.prev_hash == GENESIS_HASH
    assert second.prev_hash == first.entry_hash
    assert third.prev_hash == second.entry_hash
    assert len({first.entry_hash, second.entry_hash, third.entry_hash}) == 3

    result = await store.verify_chain("tenant-a")
    assert result.ok is True
    assert result.checked == 3


async def test_tampering_with_a_stored_row_breaks_the_chain() -> None:
    store = InMemoryAuditStore()
    await store.append(entry("task.create"))
    await store.append(entry("tool.call"))
    await store.append(entry("approval.decide"))

    store._rows[1] = replace(store._rows[1], decision="deny")

    result = await store.verify_chain("tenant-a")
    assert result.ok is False
    assert result.broken_at_seq == 2
    assert result.reason


async def test_chains_are_isolated_per_tenant() -> None:
    store = InMemoryAuditStore()
    a = await store.append(entry("task.create", tenant="tenant-a"))
    b = await store.append(entry("task.create", tenant="tenant-b"))

    assert a.chain_seq == 1
    assert b.chain_seq == 1
    assert a.entry_hash != b.entry_hash

    assert (await store.verify_chain("tenant-a")).ok is True
    assert (await store.verify_chain("tenant-b")).ok is True


def test_legacy_unchained_rows_are_reported_not_hidden() -> None:
    legacy = entry("legacy.event")
    chained = replace(legacy, chain_seq=1, prev_hash=GENESIS_HASH, entry_hash="not-checked")
    result = verify_entries("tenant-a", [legacy, chained])
    assert result.ok is False
    assert result.unchained_entries == 1


@pytest.mark.parametrize("field", ["decision", "reason", "policy_version"])
async def test_any_content_change_is_detected(field: str) -> None:
    store = InMemoryAuditStore()
    await store.append(entry("task.create"))
    store._rows[0] = replace(store._rows[0], **{field: "changed"})
    result = await store.verify_chain("tenant-a")
    assert result.ok is False
    assert result.broken_at_seq == 1
