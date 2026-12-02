"""No cross-user read, and no cross-user delete, even when the id is known."""

import os
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.domain.errors import Forbidden
from aegisloop.infrastructure.persistence.memory import PostgresMemoryStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.memory.store import InMemoryMemoryStore, MemoryQuery, MemoryRecord, default_now
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")


def _identity(user: str) -> IdentityContext:
    return IdentityContext(user, "tenant-a", user, frozenset(), None, "v1")


def _record(user: str) -> MemoryRecord:
    return MemoryRecord(
        id=str(uuid4()),
        tenant_id="tenant-a",
        user_id=user,
        kind="preference",
        content="private fact",
        visibility="private",
        memory_scope="profile",
        source_task_id="task-1",
        source_event_seq=1,
        confidence=0.9,
        created_at=default_now(),
        embedding=(1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
    )


@pytest.fixture(params=["memory", "postgres"])
async def store(request):
    if request.param == "memory":
        yield InMemoryMemoryStore()
        return
    if not TEST_DATABASE_URL:
        pytest.skip("AEGISLOOP_TEST_DATABASE_URL is not set; skipping PostgreSQL isolation run")
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(sa.text("TRUNCATE memory_records"))
    await engine.dispose()
    database = PostgresDatabase(TEST_DATABASE_URL)
    try:
        yield PostgresMemoryStore(database.sessionmaker)
    finally:
        await database.dispose()


async def test_other_user_recall_is_empty(store) -> None:
    owner = _identity("user-a")
    record = _record("user-a")
    await store.write(record, owner)

    stranger = _identity("user-b")
    assert await store.recall(MemoryQuery(embedding=(1.0, *([0.0] * 7))), stranger) == []
    assert await store.get(record.id, stranger) is None


async def test_other_user_cannot_forget_a_known_id(store) -> None:
    owner = _identity("user-a")
    record = _record("user-a")
    await store.write(record, owner)

    stranger = _identity("user-b")
    with pytest.raises(Forbidden):
        await store.forget(record.id, stranger, now=default_now())

    assert await store.get(record.id, owner) is not None
