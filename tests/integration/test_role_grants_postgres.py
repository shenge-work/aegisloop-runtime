"""PostgreSQL role grants are durable and rebuild the PDP snapshot."""

import os

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.application.roles import RoleGrantService
from aegisloop.infrastructure.persistence.grants import PostgresRoleGrantStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.security.authz import Authorizer, AuthzAction, Role
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs AEGISLOOP_TEST_DATABASE_URL")


def _owner() -> IdentityContext:
    return IdentityContext(
        "tenant-a/admin",
        "tenant-a",
        "admin",
        frozenset({"audit:read"}),
        None,
        "v1",
        frozenset({"owner"}),
    )


def _user() -> IdentityContext:
    return IdentityContext("tenant-a/user-b", "tenant-a", "user-b", frozenset(), None, "v1")


async def test_grants_persist_and_rebuild_authorizer_snapshot() -> None:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(sa.text("TRUNCATE authz_grants"))
    await engine.dispose()
    database = PostgresDatabase(TEST_DATABASE_URL)
    try:
        store = PostgresRoleGrantStore(database.sessionmaker)
        service = RoleGrantService(store)
        await service.grant(
            tenant_id="tenant-a", subject="tenant-a/user-b", role="operator", actor=_owner()
        )
        assert len(await store.list_grants("tenant-a")) == 1

        authorizer = Authorizer("enforce")
        await service.refresh(authorizer)
        assert authorizer.effective_roles(_user()) == frozenset({Role.OPERATOR, Role.VIEWER})
        assert authorizer.authorize(_user(), AuthzAction.TASK_CREATE).allowed

        await service.revoke(
            tenant_id="tenant-a", subject="tenant-a/user-b", role="operator", actor=_owner()
        )
        await service.refresh(authorizer)
        assert authorizer.effective_roles(_user()) == frozenset()
        assert not authorizer.authorize(_user(), AuthzAction.TASK_CREATE).allowed
    finally:
        await database.dispose()
