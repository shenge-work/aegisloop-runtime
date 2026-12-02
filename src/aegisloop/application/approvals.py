"""Approval flow: request, decide with separation of duties, consume exactly once."""

from collections.abc import Callable
from datetime import datetime, timedelta

from aegisloop.application.ports import ApprovalStore, AuditStore
from aegisloop.domain.approval import Approval, ApprovalRejected, ApprovalStatus
from aegisloop.domain.audit import AuditEntry
from aegisloop.domain.errors import ResourceNotFound
from aegisloop.domain.models import Task, utc_now
from aegisloop.security.identity import IdentityContext

DECIDE_SCOPE = "approvals:decide"


class ApprovalService:
    def __init__(
        self,
        approvals: ApprovalStore,
        audit: AuditStore,
        *,
        ttl_seconds: int = 900,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._approvals = approvals
        self._audit = audit
        self._ttl = ttl_seconds
        self._clock = clock

    async def request(
        self,
        identity: IdentityContext,
        task: Task,
        *,
        action: str,
        required_scope: str,
        trace_id: str,
    ) -> Approval:
        if not identity.owns(task.tenant_id, task.user_id):
            raise ResourceNotFound("task")
        if not action or not required_scope:
            raise ApprovalRejected("an approval needs an action and a scope")
        approval = Approval(
            task_id=task.id,
            tenant_id=task.tenant_id,
            user_id=task.user_id,
            action=action,
            required_scope=required_scope,
            expires_at=self._clock() + timedelta(seconds=self._ttl),
            policy_version=identity.policy_version,
            trace_id=trace_id,
        )
        await self._approvals.add(approval)
        await self._record(identity, approval, "request", "pending", "requested by the task owner")
        return approval

    async def decide(
        self,
        approver: IdentityContext,
        approval_id: str,
        *,
        approve: bool,
        trace_id: str,
    ) -> Approval:
        approval = await self._approvals.get(approval_id)
        # Same answer for "not found", "wrong tenant" and "not allowed to decide".
        if approval is None or approval.tenant_id != approver.tenant_id:
            raise ResourceNotFound("approval")
        if DECIDE_SCOPE not in approver.scopes:
            raise ResourceNotFound("approval")
        if approver.user_id == approval.user_id:
            raise ApprovalRejected("a request cannot approve itself")

        now = self._clock()
        if approval.status is not ApprovalStatus.PENDING:
            raise ApprovalRejected(f"approval is {approval.status.value}")
        if now >= approval.expires_at:
            expired = _with(approval, status=ApprovalStatus.EXPIRED)
            await self._approvals.save(expired)
            await self._record(approver, expired, "decide", "deny", "approval expired")
            raise ApprovalRejected("approval expired")

        decided = _with(
            approval,
            status=ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED,
            decided_by=approver.user_id,
            decided_at=now,
        )
        await self._approvals.save(decided)
        await self._record(
            approver, decided, "decide", "allow" if approve else "deny", "separation of duties"
        )
        return decided

    async def consume(
        self,
        identity: IdentityContext,
        approval_id: str,
        *,
        action: str,
        required_scope: str,
        trace_id: str,
    ) -> Approval:
        approval = await self._approvals.get(approval_id)
        if approval is None or not identity.owns(approval.tenant_id, approval.user_id):
            raise ResourceNotFound("approval")
        if approval.status is not ApprovalStatus.APPROVED:
            raise ApprovalRejected(f"approval is {approval.status.value}")
        if approval.action != action or approval.required_scope != required_scope:
            raise ApprovalRejected("approval does not cover this action")
        if self._clock() >= approval.expires_at:
            raise ApprovalRejected("approval expired")

        consumed = _with(approval, status=ApprovalStatus.CONSUMED)
        await self._approvals.save(consumed)
        await self._record(identity, consumed, "consume", "allow", "single use")
        return consumed

    async def _record(
        self,
        actor: IdentityContext,
        approval: Approval,
        action: str,
        decision: str,
        reason: str,
    ) -> None:
        await self._audit.append(
            AuditEntry(
                tenant_id=approval.tenant_id,
                user_id=approval.user_id,
                actor_subject=actor.subject,
                action=f"approval:{action}",
                resource_type="approval",
                resource_id=approval.id,
                decision=decision,
                reason=reason,
                policy_version=actor.policy_version,
                trace_id=approval.trace_id,
            )
        )


def _with(approval: Approval, **changes) -> Approval:
    values = {slot: getattr(approval, slot) for slot in approval.__slots__}
    values.update(changes)
    return Approval(**values)
