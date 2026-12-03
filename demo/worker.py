"""A real worker process: claim a lease, replay state, commit one step at a time.

Run it as `python -m demo.worker --task-id ...`. `--crash-after N` exits hard after N
committed events, which is how the recovery shot is produced without faking a kill.
"""

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Any

import sqlalchemy as sa

from aegisloop.application.tool_executor import ToolExecutor
from aegisloop.domain.budget import ensure_model_budget, ensure_tool_budget
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.errors import BudgetExhausted
from aegisloop.domain.models import utc_now
from aegisloop.domain.reducer import apply, empty_state
from aegisloop.execution.fenced import FencedEventStore
from aegisloop.infrastructure.artifacts import LocalArtifactStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase, PostgresEventStore
from aegisloop.infrastructure.persistence.projection import PostgresTaskProjector
from aegisloop.infrastructure.persistence.tool_calls import PostgresToolInvocationStore
from demo.artifacts import FileScopedArtifactStore
from demo.scenario import SERVER, analyst, build_gateway, build_server, digest, scripted_step

MAX_MODEL_STEPS = 3


def _db(dsn: str) -> PostgresDatabase:
    return PostgresDatabase(dsn)


async def load_state(db: PostgresDatabase, task_id: str) -> Any:
    async with db.sessionmaker() as session:
        events = [event async for event in PostgresEventStore(session).stream_after(task_id, 0)]
    state = empty_state(task_id)
    for event in events:
        state = apply(state, event)
    return state


async def commit(db, attempt, event_type: EventType, payload: dict[str, Any]):
    async with db.sessionmaker() as session, session.begin():
        fenced = FencedEventStore(PostgresEventStore(session), db.attempt_queue)
        return await fenced.append(
            attempt,
            event_type,
            payload,
            now=utc_now(),
            projector=PostgresTaskProjector(session),
        )


async def approved(db: PostgresDatabase, task_id: str, action: str) -> bool:
    async with db.sessionmaker() as session:
        row = (
            await session.execute(
                sa.text(
                    "SELECT 1 FROM approvals WHERE task_id = :task AND action = :action "
                    "AND status = 'APPROVED' LIMIT 1"
                ),
                {"task": task_id, "action": action},
            )
        ).first()
    return row is not None


async def claim_for(queue, task_id: str, worker_id: str, lease_seconds: int):
    """Only this task's attempt may be claimed; other tasks are left untouched."""
    for attempt_no in range(4):
        attempt = await queue.claim_task(
            task_id, worker_id, now=utc_now(), lease_seconds=lease_seconds
        )
        if attempt is not None:
            return attempt
        if attempt_no < 3:
            await asyncio.sleep(0.5)
    return None


async def run(
    dsn: str,
    task_id: str,
    *,
    artifact_root: Path,
    crash_after: int = 0,
    pause_after: int = 0,
    lease_seconds: int = 30,
    max_model_steps: int = MAX_MODEL_STEPS,
) -> int:
    db = _db(dsn)
    queue = db.attempt_queue
    worker_id = f"demo-worker-{os.getpid()}"

    attempt = await claim_for(queue, task_id, worker_id, lease_seconds)
    if attempt is None:
        return 4

    identity = analyst()
    artifacts = FileScopedArtifactStore(
        LocalArtifactStore(artifact_root), artifact_root.parent / "owners.json"
    )
    server = build_server(artifacts, identity)
    gateway = build_gateway(server, ToolExecutor(PostgresToolInvocationStore(db.sessionmaker)))

    state = await load_state(db, task_id)
    committed = 0
    if state.status is TaskStatus.PENDING:
        event = await commit(db, attempt, EventType.TASK_STARTED, {"worker_id": worker_id})
        state = apply(state, event)
        committed += 1
        if crash_after and committed >= crash_after:
            os._exit(137)
    while state.model_calls < max_model_steps:
        step = state.model_calls + 1
        try:
            ensure_model_budget(state)
        except BudgetExhausted as exc:
            await commit(
                db,
                attempt,
                EventType.TASK_FAILED,
                {
                    "failure": {"code": exc.code, "message": str(exc)},
                    "budget": state.budget,
                },
            )
            await queue.complete(attempt.id, worker_id, attempt.fencing_token)
            return 2
        response = scripted_step(step, max_model_steps)
        event = await commit(
            db,
            attempt,
            EventType.MODEL_RESULT_COMMITTED,
            {"inline": response, "sha256": digest(response), "usage": response.get("usage")},
        )
        state = apply(state, event)
        committed += 1
        if crash_after and committed >= crash_after:
            os._exit(137)
        if pause_after and committed == pause_after:
            await asyncio.sleep(600)

        if response["type"] == "tool_call":
            try:
                ensure_tool_budget(state)
            except BudgetExhausted as exc:
                await commit(
                    db,
                    attempt,
                    EventType.TASK_FAILED,
                    {
                        "failure": {"code": exc.code, "message": str(exc)},
                        "budget": state.budget,
                    },
                )
                await queue.complete(attempt.id, worker_id, attempt.fencing_token)
                return 2
            tool_name = response["tool"]
            if tool_name == "write_report" and not await approved(db, task_id, tool_name):
                return 3
            envelope = await gateway.invoke(
                identity,
                SERVER,
                tool_name,
                response["arguments"],
                f"{task_id}:{step}:{tool_name}",
            )
            result = envelope["content"][0]["json"]
            payload = {
                "tool": tool_name,
                "step": step,
                "result": result,
                "artifact_uri": result.get("artifact_uri"),
                "sha256": result.get("sha256"),
            }
            event = await commit(db, attempt, EventType.TOOL_RESULT_COMMITTED, payload)
            state = apply(state, event)
            committed += 1
            if crash_after and committed >= crash_after:
                os._exit(137)
            if pause_after and committed == pause_after:
                await asyncio.sleep(600)

    event = await commit(
        db,
        attempt,
        EventType.TASK_SUCCEEDED,
        {"model_calls": state.model_calls, "tool_calls": state.tool_calls},
    )
    state = apply(state, event)

    await queue.complete(attempt.id, worker_id, attempt.fencing_token)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one demo task to completion")
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--dsn", default=os.environ.get("AEGISLOOP_DATABASE_URL", ""))
    parser.add_argument("--artifacts", type=Path, default=Path(".dev/demo-artifacts"))
    parser.add_argument("--crash-after", type=int, default=0)
    parser.add_argument("--pause-after", type=int, default=0)
    parser.add_argument("--lease-seconds", type=int, default=30)
    parser.add_argument("--max-model-steps", type=int, default=MAX_MODEL_STEPS)
    args = parser.parse_args()
    if not args.dsn:
        sys.exit("AEGISLOOP_DATABASE_URL or --dsn is required")
    code = asyncio.run(
        run(
            args.dsn,
            args.task_id,
            artifact_root=args.artifacts,
            crash_after=args.crash_after,
            pause_after=args.pause_after,
            lease_seconds=args.lease_seconds,
            max_model_steps=args.max_model_steps,
        )
    )
    print(f"worker exit={code}")
    sys.exit(code)


if __name__ == "__main__":
    main()
