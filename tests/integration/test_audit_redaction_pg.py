"""The PostgreSQL audit store stores only the redacted reason."""

import os
import uuid

import pytest
import sqlalchemy as sa

from aegisloop.domain.audit import AuditEntry
from aegisloop.infrastructure.persistence.governance import PostgresAuditStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


async def test_pg_audit_reason_has_no_provider_key() -> None:
    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        async with db.sessionmaker() as session, session.begin():
            await session.execute(sa.text("TRUNCATE audit_log"))
        store = PostgresAuditStore(db.sessionmaker)
        sealed = await store.append(
            AuditEntry(
                tenant_id=f"tenant-{uuid.uuid4().hex[:8]}",
                user_id="user-a",
                actor_subject="tenant-a/user-a",
                action="approval:decide",
                resource_type="approval",
                resource_id="a-1",
                decision="allow",
                reason="checking sk-abcdefgh12345678 before approval",
                policy_version="test",
                trace_id="trace-1",
            )
        )
        assert "sk-abcdefgh12345678" not in sealed.reason
        assert "***REDACTED***" in sealed.reason

        async with db.sessionmaker() as session:
            reason = (
                await session.execute(
                    sa.text("SELECT reason FROM audit_log WHERE id = :id"),
                    {"id": sealed.id},
                )
            ).scalar_one()
            assert "sk-abcdefgh12345678" not in reason
            assert "***REDACTED***" in reason
            verification = await store.verify_chain(sealed.tenant_id)
            assert verification.ok
            assert verification.checked == 1
    finally:
        await db.dispose()
