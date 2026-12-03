"""Escalate pending approvals at TTL half, expire them at TTL end.

Escalation is a task event plus an outbox notification, not a second approval
row: the approval id, action and scope stay the same, and the new target is a
separate tenant grant subject. Expiry closes the task exactly once.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.application.ports import AuditStore, OutboxStore
from aegisloop.domain.approval import ApprovalStatus
from aegisloop.domain.audit import AuditEntry
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.roles import RoleGrant
from aegisloop.infrastructure.persistence.postgres import PostgresEventStore
from aegisloop.infrastructure.persistence.projection import PostgresTaskProjector
from aegisloop.infrastructure.persistence.tables import approvals, tasks
from aegisloop.security.authz import AuthzAction, Role, actions_for_roles


@dataclass(frozen=True, slots=True)
class _Pending:
    approval_id: str
    task_id: str
    tenant_id: str
    user_id: str
    trace_id: str
    requested_at: datetime
    expires_at: datetime
    escalated_at: datetime | None


@dataclass(frozen=True, slots=True)
class _Notice:
    topic: str
    payload: dict[str, Any]
    tenant_id: str
    user_id: str
    approval_id: str
    trace_id: str
    reason: str
    decision: str
    now: datetime


class ApprovalSweeper:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        outbox: OutboxStore | None = None,
        audit: AuditStore | None = None,
        role_grants: Any | None = None,
        escalate_after_ratio: float = 0.5,
    ) -> None:
        self._sessions = sessionmaker
        self._outbox = outbox
        self._audit = audit
        self._grants = role_grants
        if not 0 < escalate_after_ratio < 1:
            raise ValueError("escalate_after_ratio must be between 0 and 1")
        self._ratio = escalate_after_ratio

    async def sweep(self, now: datetime) -> int:
        changed = 0
        notices: list[_Notice] = []
        async with self._sessions() as session, session.begin():
            rows = (
                (
                    await session.execute(
                        sa.select(
                            approvals.c.id,
                            approvals.c.task_id,
                            approvals.c.tenant_id,
                            approvals.c.user_id,
                            approvals.c.trace_id,
                            approvals.c.requested_at,
                            approvals.c.expires_at,
                            approvals.c.escalated_at,
                        )
                        .where(approvals.c.status == ApprovalStatus.PENDING.value)
                        .order_by(approvals.c.expires_at)
                        .limit(100)
                    )
                )
                .mappings()
                .all()
            )
            for row in rows:
                pending = _Pending(
                    approval_id=row["id"],
                    task_id=row["task_id"],
                    tenant_id=row["tenant_id"],
                    user_id=row["user_id"],
                    trace_id=row["trace_id"],
                    requested_at=row["requested_at"],
                    expires_at=row["expires_at"],
                    escalated_at=row["escalated_at"],
                )
                if now >= pending.expires_at:
                    await session.execute(
                        sa.update(approvals)
                        .where(
                            approvals.c.id == pending.approval_id,
                            approvals.c.status == ApprovalStatus.PENDING.value,
                        )
                        .values(status=ApprovalStatus.EXPIRED.value)
                    )
                    await self._close_task(session, pending.task_id, now)
                    notices.append(
                        _Notice(
                            topic="approval.expired",
                            payload=_payload(pending),
                            tenant_id=pending.tenant_id,
                            user_id=pending.user_id,
                            approval_id=pending.approval_id,
                            trace_id=pending.trace_id,
                            reason="approval expired before a decision",
                            decision="deny",
                            now=now,
                        )
                    )
                    changed += 1
                    continue
                if self._grants is None or pending.escalated_at is not None:
                    continue
                half = (
                    pending.requested_at + (pending.expires_at - pending.requested_at) * self._ratio
                )
                if now < half:
                    continue
                target, reason = await self._second_approver(pending)
                await session.execute(
                    sa.update(approvals)
                    .where(
                        approvals.c.id == pending.approval_id,
                        approvals.c.status == ApprovalStatus.PENDING.value,
                    )
                    .values(escalated_to=target, escalated_at=now)
                )
                event = await self._append_event(
                    session,
                    pending.task_id,
                    EventType.APPROVAL_ESCALATED,
                    {
                        "approval_id": pending.approval_id,
                        "escalated_to": target,
                        "reason": reason,
                        "requested_at": pending.requested_at.isoformat(),
                        "expires_at": pending.expires_at.isoformat(),
                    },
                    now,
                )
                if event is not None:
                    await PostgresTaskProjector(session).project(
                        pending.task_id, event.event_type, event.payload, now=now
                    )
                notices.append(
                    _Notice(
                        topic="approval.escalated",
                        payload={
                            **_payload(pending),
                            "escalated_to": target,
                            "reason": reason,
                        },
                        tenant_id=pending.tenant_id,
                        user_id=pending.user_id,
                        approval_id=pending.approval_id,
                        trace_id=pending.trace_id,
                        reason=reason,
                        decision="allow" if target else "deny",
                        now=now,
                    )
                )
                changed += 1

        for notice in notices:
            await self._publish(notice)
            await self._audit_notice(notice)
        return changed

    async def _second_approver(self, pending: _Pending) -> tuple[str | None, str]:
        if self._grants is None:
            return None, "no role grant store configured"
        grants: list[RoleGrant] = await self._grants.list_grants(pending.tenant_id)
        candidates = [
            grant.subject
            for grant in grants
            if grant.subject != pending.user_id and _can_decide(grant.role)
        ]
        candidate = sorted(candidates)[0] if candidates else None
        if candidate is None:
            return None, "no second approver with approvals:decide"
        return candidate, f"ttl half elapsed; escalated to {candidate}"

    async def _append_event(
        self,
        session: AsyncSession,
        task_id: str,
        event_type: EventType,
        payload: dict[str, Any],
        now: datetime,
    ) -> Any | None:
        task_row = (
            (await session.execute(sa.select(tasks.c.status).where(tasks.c.id == task_id)))
            .mappings()
            .first()
        )
        if task_row is None:
            return None
        status = TaskStatus(task_row["status"])
        if status in {TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELED}:
            return None
        events = PostgresEventStore(session)
        seq = await events.latest_seq(task_id)
        return await events.append(task_id, seq, event_type, payload)

    async def _close_task(self, session: AsyncSession, task_id: str, now: datetime) -> None:
        event = await self._append_event(
            session,
            task_id,
            EventType.APPROVAL_EXPIRED,
            {"message": "approval expired before a decision"},
            now,
        )
        if event is None:
            return
        await PostgresTaskProjector(session).project(
            task_id, event.event_type, event.payload, now=now
        )

    async def _publish(self, notice: _Notice) -> None:
        if self._outbox is None:
            return
        await self._outbox.enqueue(
            notice.topic,
            notice.payload,
            now=notice.now,
        )

    async def _audit_notice(self, notice: _Notice) -> None:
        if self._audit is None:
            return
        await self._audit.append(
            AuditEntry(
                tenant_id=notice.tenant_id,
                user_id=notice.user_id,
                actor_subject="approval-sweeper",
                action=f"approval:{notice.topic.rsplit('.', 1)[-1]}",
                resource_type="approval",
                resource_id=notice.approval_id,
                decision=notice.decision,
                reason=notice.reason,
                policy_version="approval-sweeper-v1",
                trace_id=notice.trace_id,
            )
        )


def _payload(pending: _Pending) -> dict[str, Any]:
    return {
        "approval_id": pending.approval_id,
        "task_id": pending.task_id,
        "tenant_id": pending.tenant_id,
        "user_id": pending.user_id,
        "expires_at": pending.expires_at.isoformat(),
        "requested_at": pending.requested_at.isoformat(),
    }


def _can_decide(role: str) -> bool:
    try:
        parsed = Role(role)
    except ValueError:
        return False
    return AuthzAction.APPROVAL_DECIDE in actions_for_roles(frozenset({parsed}))


__all__ = ["ApprovalSweeper"]
