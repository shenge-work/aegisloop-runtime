"""Approvals: separation of duties, expiry, single use and an audit trail."""

import os
from dataclasses import dataclass
from datetime import timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.application.approvals import ApprovalService
from aegisloop.domain.approval import ApprovalRejected, ApprovalStatus
from aegisloop.domain.errors import ResourceNotFound
from aegisloop.domain.models import Task, utc_now
from aegisloop.infrastructure.persistence.governance import (
    InMemoryApprovalStore,
    InMemoryAuditStore,
    PostgresApprovalStore,
    PostgresAuditStore,
)
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")
ACTION = "docs.write"
SCOPE = "docs:write"


@dataclass
class Clock:
    now: object

    def __call__(self):
        return self.now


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


@pytest.fixture(params=["memory", "postgres"])
async def wiring(request):
    clock = Clock(utc_now())
    if request.param == "memory":
        approvals = InMemoryApprovalStore()
        audit = InMemoryAuditStore()
    else:
        if not TEST_DATABASE_URL:
            pytest.skip("AEGISLOOP_TEST_DATABASE_URL is not set; skipping PostgreSQL approval run")
        engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
        async with engine.begin() as connection:
            await connection.execute(sa.text("TRUNCATE approvals, audit_log"))
        await engine.dispose()
        database = PostgresDatabase(TEST_DATABASE_URL)
        approvals = PostgresApprovalStore(database.sessionmaker)
        audit = PostgresAuditStore(database.sessionmaker)

    service = ApprovalService(approvals, audit, ttl_seconds=900, clock=clock)
    try:
        yield service, approvals, audit, clock
    finally:
        if request.param == "postgres":
            await database.dispose()


async def test_happy_path_is_single_use_and_audited(wiring) -> None:
    service, _, audit, _ = wiring
    owner = _identity("user-a", "tasks:write")
    approver = _identity("user-b", "approvals:decide")

    approval = await service.request(
        owner, _task(), action=ACTION, required_scope=SCOPE, trace_id="trace-1"
    )
    decided = await service.decide(approver, approval.id, approve=True, trace_id="trace-2")
    assert decided.status is ApprovalStatus.APPROVED

    consumed = await service.consume(
        owner, approval.id, action=ACTION, required_scope=SCOPE, trace_id="trace-3"
    )
    assert consumed.status is ApprovalStatus.CONSUMED

    with pytest.raises(ApprovalRejected):
        await service.consume(
            owner, approval.id, action=ACTION, required_scope=SCOPE, trace_id="trace-4"
        )

    entries = await audit.list_for("tenant-a", "user-a")
    assert [entry.action for entry in entries] == [
        "approval:request",
        "approval:decide",
        "approval:consume",
    ]
    assert all(entry.trace_id and entry.policy_version for entry in entries)


async def test_a_request_cannot_approve_itself(wiring) -> None:
    service, _, _, _ = wiring
    owner = _identity("user-a", "approvals:decide")
    approval = await service.request(
        owner, _task(), action=ACTION, required_scope=SCOPE, trace_id="t"
    )
    with pytest.raises(ApprovalRejected):
        await service.decide(owner, approval.id, approve=True, trace_id="t")


async def test_missing_scope_looks_like_a_missing_approval(wiring) -> None:
    service, _, _, _ = wiring
    owner = _identity("user-a")
    outsider = _identity("user-c", "tasks:read")
    approval = await service.request(
        owner, _task(), action=ACTION, required_scope=SCOPE, trace_id="t"
    )
    for candidate in (outsider, _identity("user-b")):
        with pytest.raises(ResourceNotFound):
            await service.decide(candidate, approval.id, approve=True, trace_id="t")


async def test_expired_approval_turns_into_expired(wiring) -> None:
    service, approvals, audit, clock = wiring
    owner = _identity("user-a")
    approver = _identity("user-b", "approvals:decide")
    approval = await service.request(
        owner, _task(), action=ACTION, required_scope=SCOPE, trace_id="trace-exp"
    )

    clock.now = clock.now + timedelta(minutes=20)
    with pytest.raises(ApprovalRejected):
        await service.decide(approver, approval.id, approve=True, trace_id="trace-exp")

    stored = await approvals.get(approval.id)
    assert stored is not None and stored.status is ApprovalStatus.EXPIRED
    entries = await audit.list_for("tenant-a", "user-a")
    assert any(entry.decision == "deny" and "expired" in entry.reason for entry in entries)


async def test_consume_checks_action_coverage(wiring) -> None:
    service, _, _, _ = wiring
    owner = _identity("user-a")
    approver = _identity("user-b", "approvals:decide")
    approval = await service.request(
        owner, _task(), action=ACTION, required_scope=SCOPE, trace_id="t"
    )
    await service.decide(approver, approval.id, approve=True, trace_id="t")

    with pytest.raises(ApprovalRejected):
        await service.consume(
            owner, approval.id, action="shell.execute", required_scope="shell:exec", trace_id="t"
        )
