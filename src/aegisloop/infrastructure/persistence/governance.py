"""Approval and audit stores. Audit rows are only ever appended."""

import asyncio
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.domain.approval import Approval, ApprovalStatus
from aegisloop.domain.audit import (
    GENESIS_HASH,
    AuditChainVerification,
    AuditEntry,
    sanitize_audit_entry,
    seal_audit_entry,
    verify_entries,
)
from aegisloop.infrastructure.persistence.tables import approvals, audit_log


def _approval(row: Any) -> Approval:
    return Approval(
        id=row["id"],
        task_id=row["task_id"],
        tenant_id=row["tenant_id"],
        user_id=row["user_id"],
        action=row["action"],
        required_scope=row["required_scope"],
        status=ApprovalStatus(row["status"]),
        requested_at=row["requested_at"],
        expires_at=row["expires_at"],
        decided_by=row["decided_by"],
        decided_at=row["decided_at"],
        escalated_to=row["escalated_to"],
        escalated_at=row["escalated_at"],
        policy_version=row["policy_version"],
        trace_id=row["trace_id"],
    )


class InMemoryApprovalStore:
    def __init__(self) -> None:
        self._rows: dict[str, Approval] = {}
        self._lock = asyncio.Lock()

    async def add(self, approval: Approval) -> None:
        async with self._lock:
            self._rows[approval.id] = approval

    async def get(self, approval_id: str) -> Approval | None:
        return self._rows.get(approval_id)

    async def save(self, approval: Approval) -> None:
        async with self._lock:
            self._rows[approval.id] = approval


class PostgresApprovalStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def add(self, approval: Approval) -> None:
        async with self._sessions() as session, session.begin():
            await session.execute(
                sa.insert(approvals).values(
                    id=approval.id,
                    task_id=approval.task_id,
                    tenant_id=approval.tenant_id,
                    user_id=approval.user_id,
                    action=approval.action,
                    required_scope=approval.required_scope,
                    status=approval.status.value,
                    requested_at=approval.requested_at,
                    expires_at=approval.expires_at,
                    decided_by=approval.decided_by,
                    decided_at=approval.decided_at,
                    escalated_to=approval.escalated_to,
                    escalated_at=approval.escalated_at,
                    policy_version=approval.policy_version,
                    trace_id=approval.trace_id,
                )
            )

    async def get(self, approval_id: str) -> Approval | None:
        async with self._sessions() as session:
            row = (
                (await session.execute(sa.select(approvals).where(approvals.c.id == approval_id)))
                .mappings()
                .first()
            )
            return None if row is None else _approval(row)

    async def save(self, approval: Approval) -> None:
        async with self._sessions() as session, session.begin():
            await session.execute(
                sa.update(approvals)
                .where(approvals.c.id == approval.id)
                .values(
                    status=approval.status.value,
                    decided_by=approval.decided_by,
                    decided_at=approval.decided_at,
                    escalated_to=approval.escalated_to,
                    escalated_at=approval.escalated_at,
                )
            )


class InMemoryAuditStore:
    def __init__(self) -> None:
        self._rows: list[AuditEntry] = []
        self._lock = asyncio.Lock()

    async def append(self, entry: AuditEntry) -> AuditEntry:
        async with self._lock:
            entry = sanitize_audit_entry(entry)
            chain = [row for row in self._rows if row.tenant_id == entry.tenant_id and row.chained]
            seq = chain[-1].chain_seq + 1 if chain else 1
            prev = chain[-1].entry_hash if chain else GENESIS_HASH
            sealed = seal_audit_entry(entry, chain_seq=seq, prev_hash=prev)
            self._rows.append(sealed)
            return sealed

    async def list_for(self, tenant_id: str, user_id: str, *, limit: int = 50) -> list[AuditEntry]:
        return [
            entry
            for entry in self._rows
            if entry.tenant_id == tenant_id and entry.user_id == user_id
        ][:limit]

    async def list_for_tenant(
        self, tenant_id: str, *, limit: int = 50, from_seq: int = 0
    ) -> list[AuditEntry]:
        rows = [row for row in self._rows if row.tenant_id == tenant_id]
        rows.sort(key=lambda row: (row.chain_seq or 0, row.created_at))
        start = next(
            (index for index, row in enumerate(rows) if row.chain_seq > from_seq), len(rows)
        )
        return rows[start : start + limit]

    async def verify_chain(self, tenant_id: str) -> AuditChainVerification:
        rows = [row for row in self._rows if row.tenant_id == tenant_id]
        return verify_entries(tenant_id, rows)


class PostgresAuditStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def append(self, entry: AuditEntry) -> AuditEntry:
        entry = sanitize_audit_entry(entry)
        async with self._sessions() as session, session.begin():
            # Serialize chain growth per tenant without a table-level lock.
            await session.execute(
                sa.text("SELECT pg_advisory_xact_lock(CAST(hashtext(:tenant) AS bigint))"),
                {"tenant": f"audit:{entry.tenant_id}"},
            )
            last = (
                (
                    await session.execute(
                        sa.select(audit_log.c.chain_seq, audit_log.c.entry_hash)
                        .where(
                            audit_log.c.tenant_id == entry.tenant_id,
                            audit_log.c.chain_seq.is_not(None),
                        )
                        .order_by(audit_log.c.chain_seq.desc())
                        .limit(1)
                    )
                )
                .mappings()
                .first()
            )
            seq = int(last["chain_seq"]) + 1 if last is not None else 1
            prev = last["entry_hash"] if last is not None else GENESIS_HASH
            sealed = seal_audit_entry(entry, chain_seq=seq, prev_hash=prev)
            await session.execute(
                sa.insert(audit_log).values(
                    id=sealed.id,
                    tenant_id=sealed.tenant_id,
                    user_id=sealed.user_id,
                    actor_subject=sealed.actor_subject,
                    action=sealed.action,
                    resource_type=sealed.resource_type,
                    resource_id=sealed.resource_id,
                    decision=sealed.decision,
                    reason=sealed.reason,
                    policy_version=sealed.policy_version,
                    trace_id=sealed.trace_id,
                    created_at=sealed.created_at,
                    chain_seq=sealed.chain_seq,
                    prev_hash=sealed.prev_hash,
                    entry_hash=sealed.entry_hash,
                )
            )
            return sealed

    async def list_for(self, tenant_id: str, user_id: str, *, limit: int = 50) -> list[AuditEntry]:
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    sa.select(audit_log)
                    .where(audit_log.c.tenant_id == tenant_id, audit_log.c.user_id == user_id)
                    .order_by(audit_log.c.created_at)
                    .limit(limit)
                )
            ).mappings()
            return [_audit_entry(row) for row in rows]

    async def list_for_tenant(
        self, tenant_id: str, *, limit: int = 50, from_seq: int = 0
    ) -> list[AuditEntry]:
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    sa.select(audit_log)
                    .where(audit_log.c.tenant_id == tenant_id, audit_log.c.chain_seq > from_seq)
                    .order_by(audit_log.c.chain_seq)
                    .limit(limit)
                )
            ).mappings()
            return [_audit_entry(row) for row in rows]

    async def verify_chain(self, tenant_id: str) -> AuditChainVerification:
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    sa.select(audit_log)
                    .where(audit_log.c.tenant_id == tenant_id)
                    .order_by(audit_log.c.chain_seq)
                )
            ).mappings()
            return verify_entries(tenant_id, [_audit_entry(row) for row in rows])


def _audit_entry(row: Any) -> AuditEntry:
    return AuditEntry(
        id=row["id"],
        tenant_id=row["tenant_id"],
        user_id=row["user_id"],
        actor_subject=row["actor_subject"],
        action=row["action"],
        resource_type=row["resource_type"],
        resource_id=row["resource_id"],
        decision=row["decision"],
        reason=row["reason"],
        policy_version=row["policy_version"],
        trace_id=row["trace_id"],
        created_at=row["created_at"],
        chain_seq=row["chain_seq"] or 0,
        prev_hash=row["prev_hash"] or "",
        entry_hash=row["entry_hash"] or "",
    )
