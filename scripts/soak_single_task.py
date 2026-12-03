"""One task, one worker, continuous wall time above 30 minutes.

The model is deliberately slow: each step sleeps `--step-seconds`, so the lease
keeper must renew across many model calls. The final answer ends the task.
"""

import argparse
import asyncio
import json
import os
import time
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa

from aegisloop.application.tasks import TaskService
from aegisloop.execution.pool import WorkerPool
from aegisloop.execution.runner import TaskRunner
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.security.identity import IdentityContext


class SlowModel:
    def __init__(self, *, steps: int, delay: float) -> None:
        self.steps = steps
        self.delay = delay
        self.calls = 0

    async def invoke(self, request: dict[str, Any]) -> dict[str, Any]:
        self.calls += 1
        await asyncio.sleep(self.delay)
        if self.calls >= self.steps:
            return {
                "type": "final_answer",
                "content": f"finished after {self.steps} slow steps",
                "usage": {"input_tokens": 500, "output_tokens": 100},
            }
        return {
            "type": "continue",
            "content": f"step {self.calls}",
            "usage": {"input_tokens": 500, "output_tokens": 100},
        }


def _identity() -> IdentityContext:
    return IdentityContext(
        subject="tenant-a/soak",
        tenant_id="tenant-a",
        user_id="soak",
        scopes=frozenset(),
        session_id=None,
        policy_version="soak",
    )


async def _status(db: PostgresDatabase, task_id: str) -> str:
    async with db.sessionmaker() as session:
        return (
            await session.execute(
                sa.text("SELECT status FROM tasks WHERE id = :id"), {"id": task_id}
            )
        ).scalar_one()


async def run(args: argparse.Namespace) -> dict[str, Any]:
    db = PostgresDatabase(args.url)
    steps = max(1, args.steps or round(args.minutes * 60 / args.step_seconds))
    model = SlowModel(steps=steps, delay=args.step_seconds)
    try:
        service = TaskService(unit_of_work=db.unit_of_work, attempts=db.attempt_queue)
        task = await service.create_task(
            _identity(),
            goal=f"single task soak for {args.minutes} minutes",
            client_request_id=f"soak-single-{int(time.time())}",
            harness_version="soak-single-v1",
            model_config={"provider": "slow-scripted"},
            budget={"max_tokens": steps * 600 + 1_000, "max_tool_calls": 0},
        )
        pool = WorkerPool(
            db.attempt_queue,
            TaskRunner(db.sessionmaker, model, max_steps=steps).handle,
            size=1,
            lease_seconds=args.lease_seconds,
            heartbeat_interval_seconds=args.heartbeat_seconds,
            poll_interval_seconds=2,
        )
        started = datetime.now(UTC)
        pool.start()
        try:
            while True:
                status = await _status(db, task.id)
                if status in {"SUCCEEDED", "FAILED", "CANCELED"}:
                    break
                await asyncio.sleep(10)
        finally:
            await pool.stop()
        finished = datetime.now(UTC)

        async with db.sessionmaker() as session:
            events = (
                (
                    await session.execute(
                        sa.text(
                            "SELECT event_seq, event_type FROM task_events "
                            "WHERE task_id = :id ORDER BY event_seq"
                        ),
                        {"id": task.id},
                    )
                )
                .mappings()
                .all()
            )
            usage = (
                (
                    await session.execute(
                        sa.text("SELECT tokens_used, tool_calls_used FROM tasks WHERE id = :id"),
                        {"id": task.id},
                    )
                )
                .mappings()
                .one()
            )
        seqs = [row["event_seq"] for row in events]
        return {
            "task_id": task.id,
            "status": status,
            "steps": steps,
            "step_seconds": args.step_seconds,
            "model_calls": model.calls,
            "wall_seconds": round((finished - started).total_seconds(), 1),
            "started_at": started.isoformat(),
            "finished_at": finished.isoformat(),
            "event_count": len(events),
            "seqs_gap_free": seqs == list(range(1, len(seqs) + 1)),
            "tokens_used": usage["tokens_used"],
            "tool_calls_used": usage["tool_calls_used"],
        }
    finally:
        await db.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=os.environ.get("AEGISLOOP_DATABASE_URL"))
    parser.add_argument("--minutes", type=float, default=31)
    parser.add_argument("--step-seconds", type=float, default=75)
    parser.add_argument("--steps", type=int, default=0)
    parser.add_argument("--lease-seconds", type=int, default=180)
    parser.add_argument("--heartbeat-seconds", type=float, default=60)
    args = parser.parse_args()
    if not args.url:
        raise SystemExit("--url or AEGISLOOP_DATABASE_URL is required")
    result = asyncio.run(run(args))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
