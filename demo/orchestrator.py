"""Prepare tasks, request approvals, and read back committed evidence."""

from pathlib import Path
from typing import Any

from aegisloop.application.approvals import ApprovalService
from aegisloop.application.tasks import TaskService
from aegisloop.domain.models import Task
from aegisloop.domain.reducer import apply, empty_state, state_hash
from aegisloop.infrastructure.persistence.governance import (
    PostgresApprovalStore,
    PostgresAuditStore,
)
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase, PostgresEventStore
from demo.scenario import GOAL, HARNESS, analyst, reviewer


async def prepare_task(
    url: str,
    client_request_id: str,
    *,
    approve_write: bool = True,
    budget: dict[str, int] | None = None,
) -> Task:
    db = PostgresDatabase(url)
    try:
        service = TaskService(unit_of_work=db.unit_of_work, attempts=db.attempt_queue)
        task = await service.create_task(
            analyst(),
            goal=GOAL,
            client_request_id=client_request_id,
            harness_version=HARNESS,
            model_config={"provider": "deterministic", "model": "demo-scripted-v1"},
            budget=budget or {"max_tokens": 2_000, "max_tool_calls": 4},
        )
        if approve_write:
            approvals = ApprovalService(
                PostgresApprovalStore(db.sessionmaker), PostgresAuditStore(db.sessionmaker)
            )
            approval = await approvals.request(
                analyst(),
                task,
                action="write_report",
                required_scope="tools:write",
                trace_id=task.id,
            )
            await approvals.decide(reviewer(), approval.id, approve=True, trace_id=task.id)
        return task
    finally:
        await db.dispose()


async def read_evidence(url: str, task_id: str) -> dict[str, Any]:
    db = PostgresDatabase(url)
    try:
        async with db.sessionmaker() as session:
            events = [event async for event in PostgresEventStore(session).stream_after(task_id, 0)]
        state = empty_state(task_id)
        for event in events:
            state = apply(state, event)
        return {
            "task_id": task_id,
            "state": state,
            "state_hash": state_hash(state),
            "events": events,
            "seqs": [event.event_seq for event in events],
            "artifact_uris": [
                event.payload["artifact_uri"]
                for event in events
                if event.payload.get("artifact_uri")
            ],
        }
    finally:
        await db.dispose()


def normalized_hash(evidence: dict[str, Any]) -> str:
    """Hash the state without the task id, so two runs of the same goal compare."""
    import hashlib
    import json

    data = evidence["state"].to_dict()
    data.pop("task_id", None)
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def artifact_root(base: Path) -> Path:
    return base / "artifacts"
