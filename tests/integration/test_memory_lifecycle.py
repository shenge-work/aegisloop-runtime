"""Memory lifecycle: recall, supersede and forget across two backends."""

import os
from dataclasses import replace
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.domain.errors import Forbidden
from aegisloop.infrastructure.persistence.memory import PostgresMemoryStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.memory.store import (
    EMBEDDING_DIM,
    InMemoryMemoryStore,
    MemoryQuery,
    MemoryRecord,
    MemoryRejected,
    MemoryWriteGate,
    default_now,
)
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")
GATE = MemoryWriteGate()


def _identity(user: str = "user-a", tenant: str = "tenant-a") -> IdentityContext:
    return IdentityContext(user, tenant, user, frozenset(), None, "v1")


def _vector(hot: int, dim: int = EMBEDDING_DIM) -> tuple[float, ...]:
    return tuple(1.0 if index == hot else 0.0 for index in range(dim))


def _record(
    *,
    user: str = "user-a",
    task: str = "task-1",
    hot: int = 0,
    content: str = "user prefers concise answers",
    supersedes: str | None = None,
    confidence: float = 0.9,
) -> MemoryRecord:
    return MemoryRecord(
        id=str(uuid4()),
        tenant_id="tenant-a",
        user_id=user,
        kind="preference",
        content=content,
        visibility="private",
        memory_scope="profile",
        source_task_id=task,
        source_event_seq=1,
        confidence=confidence,
        created_at=default_now(),
        supersedes=supersedes,
        embedding=_vector(hot),
    )


async def _remember(store, record: MemoryRecord, identity: IdentityContext) -> MemoryRecord:
    GATE.check(record, identity)
    return await store.write(record, identity)


@pytest.fixture(params=["memory", "postgres"])
async def store(request):
    if request.param == "memory":
        yield InMemoryMemoryStore()
        return
    if not TEST_DATABASE_URL:
        pytest.skip("AEGISLOOP_TEST_DATABASE_URL is not set; skipping PostgreSQL memory run")
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(sa.text("TRUNCATE memory_records"))
    await engine.dispose()
    database = PostgresDatabase(TEST_DATABASE_URL)
    try:
        yield PostgresMemoryStore(database.sessionmaker)
    finally:
        await database.dispose()


async def test_recall_crosses_tasks_for_the_same_user(store) -> None:
    identity = _identity()
    first = _record(task="task-1", hot=0, content="prefers concise answers")
    second = _record(task="task-2", hot=1, content="works in Asia/Shanghai")

    await _remember(store, first, identity)
    await _remember(store, second, identity)

    nearest = await store.recall(MemoryQuery(embedding=_vector(0), limit=2), identity)
    assert [record.content for record in nearest] == [
        "prefers concise answers",
        "works in Asia/Shanghai",
    ]


async def test_supersede_hides_the_old_fact(store) -> None:
    identity = _identity()
    old = _record(content="prefers long answers")
    await _remember(store, old, identity)

    new = _record(content="prefers concise answers", supersedes=old.id)
    await _remember(store, new, identity)

    recalled = await store.recall(MemoryQuery(embedding=_vector(0), limit=5), identity)
    assert [record.content for record in recalled] == ["prefers concise answers"]
    assert await store.get(old.id, identity) is not None, "history is kept, only hidden"


async def test_forget_leaves_a_tombstone_without_text(store) -> None:
    identity = _identity()
    record = _record(content="account number 12345")
    await _remember(store, record, identity)

    await store.forget(record.id, identity, now=default_now())

    assert await store.get(record.id, identity) is None
    assert await store.recall(MemoryQuery(embedding=_vector(0), limit=5), identity) == []

    if isinstance(store, PostgresMemoryStore):
        engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
        async with engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        sa.text("SELECT content, deleted_at FROM memory_records WHERE id = :id"),
                        {"id": record.id},
                    )
                )
                .mappings()
                .one()
            )
        await engine.dispose()
        assert row["content"] == "", "the tombstone keeps no text, not just a hidden row"
        assert row["deleted_at"] is not None


async def test_gate_rejects_low_confidence_and_missing_source(store) -> None:
    identity = _identity()
    with pytest.raises(MemoryRejected):
        GATE.check(_record(confidence=0.2), identity)

    broken = _record()
    with pytest.raises(MemoryRejected):
        GATE.check(
            MemoryRecord(
                **{**{f: getattr(broken, f) for f in broken.__slots__}, "source_event_seq": 0}
            ),
            identity,
        )


async def test_gate_enforces_the_records_own_dimension() -> None:
    identity = _identity()
    GATE.check(_record(), identity)

    wide = replace(_record(), embedding=_vector(0, dim=16), embedding_dim=16)
    GATE.check(wide, identity)

    with pytest.raises(MemoryRejected):
        GATE.check(replace(wide, embedding=_vector(0, dim=8)), identity)


async def test_supersede_of_another_users_memory_is_refused(store) -> None:
    owner = _identity("user-a")
    old = _record(user="user-a")
    await _remember(store, old, owner)

    intruder = _identity("user-b")
    with pytest.raises(Forbidden):
        await store.write(_record(user="user-b", supersedes=old.id), intruder)
