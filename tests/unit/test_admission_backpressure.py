"""Admission backpressure: one global inflight cap, no side effects on rejection."""

import pytest

from aegisloop.application.tasks import TaskService
from aegisloop.core.config import Settings
from aegisloop.domain.errors import QueueSaturated
from aegisloop.infrastructure.persistence.in_memory import (
    InMemoryAttemptQueue,
    InMemoryEventStore,
    InMemoryTaskRepository,
)
from aegisloop.security.identity import IdentityContext


def _identity() -> IdentityContext:
    return IdentityContext(
        subject="tenant-a/user-a",
        tenant_id="tenant-a",
        user_id="user-a",
        scopes=frozenset({"tasks:write"}),
        session_id=None,
        policy_version="v1",
    )


async def _create(service: TaskService, request_id: str):
    return await service.create_task(
        _identity(),
        goal="work",
        client_request_id=request_id,
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 10},
    )


async def test_cap_rejects_without_creating_or_queueing() -> None:
    tasks = InMemoryTaskRepository()
    service = TaskService(
        tasks,
        InMemoryEventStore(),
        attempts=InMemoryAttemptQueue(),
        max_inflight=1,
    )

    await _create(service, "req-1")
    with pytest.raises(QueueSaturated) as excinfo:
        await _create(service, "req-2")

    assert excinfo.value.code == "QUEUE_SATURATED"
    assert excinfo.value.limit == 1
    assert await tasks.count_active() == 1


async def test_zero_means_unlimited() -> None:
    tasks = InMemoryTaskRepository()
    service = TaskService(
        tasks,
        InMemoryEventStore(),
        attempts=InMemoryAttemptQueue(),
        max_inflight=0,
    )

    for index in range(3):
        await _create(service, f"req-{index}")
    assert await tasks.count_active() == 3


def test_defaults_preserve_existing_behavior(monkeypatch) -> None:
    for name in ("WORKER_MAX_INFLIGHT", "MODEL_CONCURRENCY", "TOOL_CONCURRENCY"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)

    assert settings.worker_max_inflight == 0
    assert settings.model_concurrency == 0
    assert settings.tool_concurrency == 0
    assert settings.queue_depth_interval_seconds > 0
    assert settings.admission_retry_after_seconds == 5


def test_retry_after_is_configurable_and_positive(monkeypatch) -> None:
    monkeypatch.setenv("ADMISSION_RETRY_AFTER_SECONDS", "2")
    assert Settings(_env_file=None).admission_retry_after_seconds == 2

    monkeypatch.setenv("ADMISSION_RETRY_AFTER_SECONDS", "0")
    with pytest.raises(ValueError, match="admission_retry_after_seconds"):
        Settings(_env_file=None)
