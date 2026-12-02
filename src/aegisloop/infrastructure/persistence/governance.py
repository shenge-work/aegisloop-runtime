"""Approval and audit stores. Audit rows are only ever appended."""

import asyncio
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.domain.approval import Approval, ApprovalStatus
from aegisloop.domain.audit import AuditEntry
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
                )
            )


class InMemoryAuditStore:
    def __init__(self) -> None:
        self._rows: list[AuditEntry] = []
        self._lock = asyncio.Lock()

    async def append(self, entry: AuditEntry) -> None:
        async with self._lock:
            self._rows.append(entry)

    async def list_for(self, tenant_id: str, user_id: str, *, limit: int = 50) -> list[AuditEntry]:
        return [
            entry
            for entry in self._rows
            if entry.tenant_id == tenant_id and entry.user_id == user_id
        ][:limit]


class PostgresAuditStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def append(self, entry: AuditEntry) -> None:
        async with self._sessions() as session, session.begin():
            await session.execute(
                sa.insert(audit_log).values(
                    id=entry.id,
                    tenant_id=entry.tenant_id,
                    user_id=entry.user_id,
                    actor_subject=entry.actor_subject,
                    action=entry.action,
                    resource_type=entry.resource_type,
                    resource_id=entry.resource_id,
                    decision=entry.decision,
                    reason=entry.reason,
                    policy_version=entry.policy_version,
                    trace_id=entry.trace_id,
                    created_at=entry.created_at,
                )
            )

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
            return [
                AuditEntry(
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
                )
                for row in rows
            ]
