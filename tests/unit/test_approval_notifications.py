"""Approval events reach the outbox instead of disappearing in memory."""

from aegisloop.application.approvals import ApprovalService
from aegisloop.domain.models import Task, utc_now
from aegisloop.infrastructure.persistence.governance import (
    InMemoryApprovalStore,
    InMemoryAuditStore,
)
from aegisloop.infrastructure.persistence.outbox import InMemoryOutboxStore
from aegisloop.security.identity import IdentityContext


def _identity(user: str, *scopes: str) -> IdentityContext:
    return IdentityContext(user, "tenant-a", user, frozenset(scopes), None, "p-2026-12")


def _task() -> Task:
    return Task(
        tenant_id="tenant-a",
        user_id="user-a",
        goal="write a doc",
        harness_version="h1-basic-v1",
        model_config={"model": "fake"},
        budget={"max_tokens": 100},
    )


async def test_request_and_decision_are_published() -> None:
    outbox = InMemoryOutboxStore()
    service = ApprovalService(
        InMemoryApprovalStore(),
        InMemoryAuditStore(),
        outbox=outbox,
        clock=lambda: utc_now(),
    )
    owner = _identity("user-a", "tasks:write")
    approver = _identity("user-b", "approvals:decide")

    approval = await service.request(
        owner, _task(), action="docs.write", required_scope="docs:write", trace_id="trace-1"
    )
    pending = await outbox.pending(limit=10)
    assert [message.topic for message in pending] == ["approval.requested"]
    assert pending[0].payload["approval_id"] == approval.id
    assert pending[0].payload["expires_at"] == approval.expires_at.isoformat()

    await service.decide(approver, approval.id, approve=True, trace_id="trace-2")
    pending = await outbox.pending(limit=10)
    assert [message.topic for message in pending] == [
        "approval.requested",
        "approval.decided",
    ]
    assert pending[1].payload["approved"] is True
    assert pending[1].payload["decided_by"] == "user-b"


async def test_service_without_outbox_still_works() -> None:
    service = ApprovalService(InMemoryApprovalStore(), InMemoryAuditStore())
    approval = await service.request(
        _identity("user-a", "tasks:write"),
        _task(),
        action="docs.write",
        required_scope="docs:write",
        trace_id="trace-1",
    )
    assert approval.status.value == "PENDING"
