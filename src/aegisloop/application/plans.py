"""Plan-level approval: approve the plan, then dispatch one normal task."""

from collections.abc import Callable
from datetime import datetime, timedelta

from aegisloop.application.ports import AuditStore
from aegisloop.application.tasks import TaskService
from aegisloop.domain.approval import ApprovalRejected
from aegisloop.domain.audit import AuditEntry
from aegisloop.domain.enums import EventType
from aegisloop.domain.errors import Forbidden, InvalidTransition, ResourceNotFound
from aegisloop.domain.models import utc_now
from aegisloop.domain.plan import PlanProposal, PlanStatus
from aegisloop.infrastructure.persistence.plans import InMemoryPlanStore, PostgresPlanStore
from aegisloop.security.authz import Authorizer, AuthzAction
from aegisloop.security.identity import IdentityContext

APPROVE_SCOPE = "approvals:decide"
DEFAULT_BUDGET = {"max_tokens": 60_000, "max_tool_calls": 20}


class PlanService:
    def __init__(
        self,
        plans: InMemoryPlanStore | PostgresPlanStore,
        tasks: TaskService,
        *,
        audit: AuditStore | None = None,
        authorizer: Authorizer | None = None,
        ttl_seconds: int = 900,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._plans = plans
        self._tasks = tasks
        self._audit = audit
        self._authorizer = authorizer
        self._ttl = ttl_seconds
        self._clock = clock

    async def propose(
        self,
        identity: IdentityContext,
        *,
        goal: str,
        steps: list[dict],
        harness_version: str = "h1-basic-v1",
        model_config: dict | None = None,
        budget: dict[str, int] | None = None,
    ) -> PlanProposal:
        if not goal.strip():
            raise InvalidTransition("a plan needs a goal")
        if not steps:
            raise InvalidTransition("a plan needs at least one step")
        if len(steps) > 20:
            raise InvalidTransition("a plan may have at most 20 steps")
        clean_steps: list[dict] = []
        for step in steps:
            if not isinstance(step, dict):
                raise InvalidTransition("each plan step must be an object")
            title = str(step.get("title") or step.get("action") or "").strip()
            if not title:
                raise InvalidTransition("each plan step needs a title or action")
            clean_steps.append({**step, "title": title})
        plan = PlanProposal(
            tenant_id=identity.tenant_id,
            user_id=identity.user_id,
            subject=identity.subject,
            scopes=tuple(sorted(identity.scopes)),
            roles=tuple(sorted(identity.roles)),
            goal=goal.strip(),
            steps=clean_steps,
            expires_at=self._clock() + timedelta(seconds=self._ttl),
            harness_version=harness_version,
            model_config=dict(model_config or {"provider": "fake"}),
            budget=dict(budget or DEFAULT_BUDGET),
        )
        await self._plans.add(plan)
        await self._audit_append(identity, plan, "propose", "allow", "plan proposed")
        return plan

    async def list_plans(self, identity: IdentityContext, *, limit: int = 50) -> list[PlanProposal]:
        approver = APPROVE_SCOPE in identity.scopes
        return await self._plans.list_for(
            tenant_id=identity.tenant_id,
            user_id=None if approver else identity.user_id,
            limit=limit,
        )

    async def get(self, identity: IdentityContext, plan_id: str) -> PlanProposal:
        plan = await self._plans.get(plan_id)
        if plan is None or plan.tenant_id != identity.tenant_id:
            raise ResourceNotFound("plan")
        if plan.user_id != identity.user_id and APPROVE_SCOPE not in identity.scopes:
            raise ResourceNotFound("plan")
        if plan.task_id:
            task = await self._tasks.peek_task(plan.task_id)
            if task is not None:
                plan = await self._plans.refresh_result(
                    plan, task_status=task.status.value, now=self._clock()
                )
        return plan

    async def decide(
        self,
        approver: IdentityContext,
        plan_id: str,
        *,
        approve: bool,
        message: str = "",
    ) -> PlanProposal:
        plan = await self._plans.get(plan_id)
        if plan is None or plan.tenant_id != approver.tenant_id:
            raise ResourceNotFound("plan")
        if APPROVE_SCOPE not in approver.scopes:
            raise ResourceNotFound("plan")
        if self._authorizer is not None:
            decision = self._authorizer.authorize(
                approver,
                AuthzAction.APPROVAL_DECIDE,
                resource={
                    "tenant_id": plan.tenant_id,
                    "user_id": plan.user_id,
                    "creator_id": plan.user_id,
                    "id": plan.id,
                },
            )
            if not decision.allowed:
                await self._audit_append(
                    approver, plan, "decide", decision.audit_decision, decision.audit_reason
                )
                raise Forbidden("AUTHZ_DENIED")
        if approver.user_id == plan.user_id:
            raise ApprovalRejected("a plan cannot approve itself")

        now = self._clock()
        if plan.status is not PlanStatus.PENDING:
            raise ApprovalRejected(f"plan is {plan.status.value}")
        if now >= plan.expires_at:
            expired = _with(
                plan,
                status=PlanStatus.EXPIRED,
                rejection_reason="plan expired",
                decided_by=approver.user_id,
                decided_at=now,
                updated_at=now,
            )
            await self._plans.save(
                expired,
                event_type=EventType.PLAN_REJECTED,
                payload={"plan_id": plan.id, "reason": "expired", "message": message},
            )
            await self._audit_append(approver, expired, "decide", "deny", "plan expired")
            raise ApprovalRejected("plan expired")

        if not approve:
            rejected = _with(
                plan,
                status=PlanStatus.REJECTED,
                rejection_reason=message or "rejected",
                decided_by=approver.user_id,
                decided_at=now,
                updated_at=now,
            )
            await self._plans.save(
                rejected,
                event_type=EventType.PLAN_REJECTED,
                payload={"plan_id": plan.id, "reason": "rejected", "message": message},
            )
            await self._audit_append(approver, rejected, "decide", "deny", "plan rejected")
            return rejected

        approved = _with(
            plan,
            status=PlanStatus.APPROVED,
            rejection_reason="",
            decided_by=approver.user_id,
            decided_at=now,
            updated_at=now,
        )
        await self._plans.save(
            approved,
            event_type=EventType.PLAN_APPROVED,
            payload={"plan_id": plan.id, "approved_by": approver.user_id},
        )
        await self._audit_append(approver, approved, "decide", "allow", "plan approved")
        return await self._dispatch(approved)

    async def sweep(self, *, now: datetime | None = None) -> int:
        current = now or self._clock()
        expired = 0
        for plan in await self._plans.pending(now=current, limit=100):
            updated = _with(
                plan,
                status=PlanStatus.EXPIRED,
                rejection_reason="plan expired",
                updated_at=current,
            )
            await self._plans.save(
                updated,
                event_type=EventType.PLAN_REJECTED,
                payload={"plan_id": plan.id, "reason": "expired"},
            )
            await self._audit_append(None, updated, "expire", "deny", "plan expired")
            expired += 1
        return expired

    async def _dispatch(self, plan: PlanProposal) -> PlanProposal:
        creator = IdentityContext(
            subject=plan.subject,
            tenant_id=plan.tenant_id,
            user_id=plan.user_id,
            scopes=frozenset(plan.scopes),
            session_id=None,
            policy_version="plan-v1",
            roles=frozenset(plan.roles),
        )
        try:
            task = await self._tasks.create_task(
                creator,
                goal=plan.dispatch_goal(),
                client_request_id=f"plan-{plan.id}",
                harness_version=plan.harness_version,
                model_config=plan.model_config,
                budget=plan.budget,
            )
        except Exception as exc:
            failed = _with(
                plan,
                status=PlanStatus.FAILED,
                result={"error": str(exc)},
                updated_at=self._clock(),
            )
            await self._plans.update(failed)
            await self._audit_append(None, failed, "dispatch", "deny", str(exc)[:500])
            raise
        dispatched = _with(
            plan,
            status=PlanStatus.DISPATCHED,
            task_id=task.id,
            result={"task_id": task.id, "status": task.status.value},
            updated_at=self._clock(),
        )
        await self._plans.update(dispatched)
        await self._audit_append(None, dispatched, "dispatch", "allow", f"task={task.id}")
        return dispatched

    async def _audit_append(
        self,
        actor: IdentityContext | None,
        plan: PlanProposal,
        action: str,
        decision: str,
        reason: str,
    ) -> None:
        if self._audit is None:
            return
        await self._audit.append(
            AuditEntry(
                tenant_id=plan.tenant_id,
                user_id=plan.user_id,
                actor_subject=actor.subject if actor is not None else "runtime",
                action=f"plan:{action}",
                resource_type="plan",
                resource_id=plan.id,
                decision=decision,
                reason=reason,
                policy_version=actor.policy_version if actor is not None else "plan-v1",
                trace_id=plan.id,
            )
        )


def _with(plan: PlanProposal, **changes) -> PlanProposal:
    values = {slot: getattr(plan, slot) for slot in plan.__slots__}
    values.update(changes)
    return PlanProposal(**values)


__all__ = ["APPROVE_SCOPE", "DEFAULT_BUDGET", "PlanService"]
