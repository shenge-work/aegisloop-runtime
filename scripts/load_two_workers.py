"""Two local worker processes, one PostgreSQL, one load: no duplicate tool effects.

This is the smallest honest multi-process test the repo can run without a second
machine. It seeds tool-calling tasks, starts two worker processes with two slots
each, waits for terminal states, then verifies from the database that every task
produced exactly one tool invocation with attempt_count=1.

The database is truncated unless --keep-data is passed. Run it only against a
development database.
"""

import argparse
import asyncio
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import sqlalchemy as sa

from aegisloop.application.tasks import TaskService
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.security.kernel import KernelContext

TABLES = (
    "tasks, task_events, task_attempts, checkpoints, tool_invocations, memory_records, "
    "outbox, approvals, audit_log, meter_events, usage_ledger, task_triggers"
)


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, min(len(ordered), int(round(p * len(ordered) + 0.5))))
    return round(ordered[rank - 1], 2)


def summarize(
    *,
    task_ids: list[str],
    tasks: list[dict[str, Any]],
    events: list[dict[str, Any]],
    invocations: list[dict[str, Any]],
    attempts: list[dict[str, Any]],
    wall_seconds: float,
) -> dict[str, Any]:
    event_counts = Counter((row["task_id"], row["event_type"]) for row in events)
    created = {
        row["task_id"]: row["created_at"] for row in events if row["event_type"] == "TASK_CREATED"
    }
    started = {
        row["task_id"]: row["created_at"] for row in events if row["event_type"] == "TASK_STARTED"
    }
    queue_latencies = [
        (started[task_id] - created[task_id]).total_seconds() * 1000
        for task_id in task_ids
        if task_id in created and task_id in started
    ]
    attempts_per_task = Counter(row["task_id"] for row in attempts)
    owners = Counter(row["lease_owner"] for row in attempts if row["lease_owner"])
    return {
        "task_count": len(task_ids),
        "wall_seconds": round(wall_seconds, 3),
        "throughput_per_second": round(len(task_ids) / wall_seconds, 3) if wall_seconds else 0,
        "statuses": dict(Counter(row["status"] for row in tasks)),
        "queue_latency_ms": {
            "p50": percentile(queue_latencies, 0.50),
            "p95": percentile(queue_latencies, 0.95),
            "max": round(max(queue_latencies, default=0), 2),
        },
        "events_per_task": {
            "model_results_min": min(
                (event_counts[(task_id, "MODEL_RESULT_COMMITTED")] for task_id in task_ids),
                default=0,
            ),
            "tool_results_min": min(
                (event_counts[(task_id, "TOOL_RESULT_COMMITTED")] for task_id in task_ids),
                default=0,
            ),
        },
        "attempts_per_task_max": max(attempts_per_task.values(), default=0),
        "attempts_owners": {str(owner): count for owner, count in owners.items()},
        "tool_invocations": len(invocations),
        "tool_invocation_statuses": dict(Counter(row["status"] for row in invocations)),
        "tool_invocation_attempts_max": max(
            (int(row["attempt_count"]) for row in invocations), default=0
        ),
    }


def assert_report(report: dict[str, Any]) -> None:
    count = report["task_count"]
    if report["statuses"] != {"SUCCEEDED": count}:
        raise SystemExit(f"not every task succeeded: {report['statuses']}")
    if report["tool_invocations"] != count:
        raise SystemExit(f"expected {count} tool invocations, saw {report['tool_invocations']}")
    if report["tool_invocation_statuses"] != {"SUCCEEDED": count}:
        raise SystemExit(f"tool invocation statuses: {report['tool_invocation_statuses']}")
    if report["tool_invocation_attempts_max"] != 1:
        raise SystemExit(
            f"a tool ran more than once: attempt_count={report['tool_invocation_attempts_max']}"
        )
    if report["attempts_per_task_max"] != 1:
        raise SystemExit(f"a task was attempted more than once: {report['attempts_per_task_max']}")
    if report["events_per_task"]["tool_results_min"] != 1:
        raise SystemExit(f"missing tool result: {report['events_per_task']}")
    if len(report["attempts_owners"]) < 2:
        message = f"both worker processes should have claimed work: {report['attempts_owners']}"
        raise SystemExit(message)


async def truncate(database: PostgresDatabase) -> None:
    async with database.sessionmaker() as session, session.begin():
        await session.execute(sa.text(f"TRUNCATE {TABLES} RESTART IDENTITY"))


async def wait_terminal(
    database: PostgresDatabase,
    task_ids: list[str],
    *,
    deadline: float,
    processes: list[subprocess.Popen],
) -> None:
    while True:
        async with database.sessionmaker() as session:
            terminal = (
                await session.execute(
                    sa.text(
                        "SELECT count(*) FROM tasks WHERE id = ANY(:ids) "
                        "AND status IN ('SUCCEEDED','FAILED','CANCELED')"
                    ),
                    {"ids": task_ids},
                )
            ).scalar_one()
        if terminal == len(task_ids):
            return
        for process in processes:
            if process.poll() is not None:
                raise SystemExit(f"a worker exited early with {process.returncode}")
        if time.monotonic() > deadline:
            raise SystemExit(f"timed out with {terminal}/{len(task_ids)} terminal")
        await asyncio.sleep(0.5)


async def seed(
    database: PostgresDatabase, count: int, run_id: str, prefix: str = "load"
) -> list[str]:
    service = TaskService(unit_of_work=database.unit_of_work)
    ids: list[str] = []
    for index in range(count):
        identity = KernelContext(
            subject=f"load/user-{index}",
            tenant_id=f"load-tenant-{index % 2}",
            user_id=f"load-user-{index % 2}",
            scopes=frozenset({"tools:call"}),
            session_id=None,
            policy_version="load-test",
            trace_id=f"{prefix}-{run_id}-{index}",
        )
        task = await service.create_task(
            identity,
            goal=f"load test task {index}",
            client_request_id=f"{prefix}-{run_id}-{index}",
            harness_version="h1-basic-v1",
            model_config={"provider": "fake_tool"},
            budget={"max_tokens": 2_000, "max_tool_calls": 2},
            priority=index % 3,
        )
        ids.append(task.id)
    return ids


async def fetch_report(
    database: PostgresDatabase,
    task_ids: list[str],
    *,
    wall_seconds: float,
) -> dict[str, Any]:
    async with database.sessionmaker() as session:
        tasks = [
            dict(row._mapping)
            for row in (
                await session.execute(
                    sa.text("SELECT id, status FROM tasks WHERE id = ANY(:ids)"), {"ids": task_ids}
                )
            )
        ]
        events = [
            dict(row._mapping)
            for row in (
                await session.execute(
                    sa.text(
                        "SELECT task_id, event_type, created_at FROM task_events "
                        "WHERE task_id = ANY(:ids) AND event_type IN "
                        "('TASK_CREATED','TASK_STARTED','MODEL_RESULT_COMMITTED','TOOL_RESULT_COMMITTED')"
                    ),
                    {"ids": task_ids},
                )
            )
        ]
        invocations = [
            dict(row._mapping)
            for row in (
                await session.execute(
                    sa.text("SELECT idempotency_key, status, attempt_count FROM tool_invocations")
                )
            )
        ]
        attempts = [
            dict(row._mapping)
            for row in (
                await session.execute(
                    sa.text(
                        "SELECT task_id, lease_owner, status FROM task_attempts "
                        "WHERE task_id = ANY(:ids)"
                    ),
                    {"ids": task_ids},
                )
            )
        ]
    return summarize(
        task_ids=task_ids,
        tasks=tasks,
        events=events,
        invocations=invocations,
        attempts=attempts,
        wall_seconds=wall_seconds,
    )


def start_workers(
    args: argparse.Namespace, env: dict[str, str], run_id: str
) -> list[subprocess.Popen]:
    processes: list[subprocess.Popen] = []
    for index in range(args.workers):
        log = Path(f"/tmp/aegisloop-load-worker-{run_id}-{index}.log")
        handle = log.open("w")
        processes.append(
            subprocess.Popen(  # noqa: S603 - local test script, fixed argv
                [sys.executable, "-c", "from aegisloop.execution.worker import main; main()"],
                env=env,
                stdout=handle,
                stderr=subprocess.STDOUT,
            )
        )
    return processes


def stop_workers(processes: list[subprocess.Popen]) -> None:
    for process in processes:
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
    for process in processes:
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()


def write_report(path: str, report: dict[str, Any]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")


async def run(args: argparse.Namespace) -> int:
    database = PostgresDatabase(args.database_url)
    if not args.keep_data:
        await truncate(database)
    await database.ping()
    run_id = uuid.uuid4().hex[:8]

    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": args.database_url,
            "AEGISLOOP_DATABASE_URL": args.database_url,
            "PERSISTENCE_BACKEND": "postgres",
            "LLM_PROVIDER": "fake_tool",
            "WORKER_CONCURRENCY": "2",
            "LEASE_SECONDS": "10",
            "HEARTBEAT_INTERVAL_SECONDS": "3",
            "STEP_TIMEOUT_SECONDS": "5",
            "WORKER_POLL_INTERVAL_SECONDS": "0.2",
            "TRIGGER_POLL_INTERVAL_SECONDS": "60",
            "OTEL_EXPORTER_OTLP_ENDPOINT": "",
        }
    )
    processes = start_workers(args, env, run_id)
    print(f"started {len(processes)} worker processes; logs in /tmp")

    try:
        if args.warmup and not args.keep_data:
            warmup_ids = await seed(database, args.warmup, run_id, prefix="warmup")
            await wait_terminal(
                database,
                warmup_ids,
                deadline=time.monotonic() + args.timeout,
                processes=processes,
            )
            await truncate(database)
        started_at = time.monotonic()
        deadline = started_at + args.timeout
        task_ids = await seed(database, args.tasks, run_id)
        print(f"seeded {len(task_ids)} tasks (run {run_id})")
        while True:
            async with database.sessionmaker() as session:
                terminal = (
                    await session.execute(
                        sa.text(
                            "SELECT count(*) FROM tasks WHERE id = ANY(:ids) "
                            "AND status IN ('SUCCEEDED','FAILED','CANCELED')"
                        ),
                        {"ids": task_ids},
                    )
                ).scalar_one()
            if terminal == len(task_ids):
                break
            for process in processes:
                if process.poll() is not None:
                    raise SystemExit(f"a worker exited early with {process.returncode}")
            if time.monotonic() > deadline:
                raise SystemExit(f"timed out with {terminal}/{len(task_ids)} terminal")
            await asyncio.sleep(0.5)
        wall = time.monotonic() - started_at
    finally:
        stop_workers(processes)

    report = await fetch_report(database, task_ids, wall_seconds=wall)
    await database.dispose()
    report["run_id"] = run_id
    report["workers"] = len(processes)
    report["concurrency_per_worker"] = 2
    report["generated_at"] = datetime.now().astimezone().isoformat()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    write_report(args.report, report)
    print(f"report written to {args.report}")
    assert_report(report)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--tasks", type=int, default=40)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--report", default="docs/load-two-workers.json")
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--keep-data", action="store_true")
    raise SystemExit(asyncio.run(run(parser.parse_args())))


if __name__ == "__main__":
    main()
