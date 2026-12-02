"""Two real OS processes race for one lease; only one may win.

Usage:
    PYTHONPATH=src .venv/bin/python scripts/lease_race.py \
        --url "postgresql+asyncpg://postgres@/aegisloop?host=/abs/.dev/pgdata" \
        --workers 2
"""

import argparse
import asyncio
import multiprocessing as mp

from aegisloop.domain.models import utc_now
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase


def _claim(url: str, worker_id: str, result: "mp.Queue") -> None:
    async def run() -> None:
        database = PostgresDatabase(url)
        try:
            attempt = await database.attempt_queue.claim(worker_id, now=utc_now(), lease_seconds=30)
            result.put((worker_id, attempt.fencing_token if attempt else None))
        finally:
            await database.dispose()

    asyncio.run(run())


async def _seed(url: str, task_id: str) -> None:
    database = PostgresDatabase(url)
    try:
        await database.attempt_queue.enqueue(task_id)
    finally:
        await database.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--task-id", default="lease-race-demo")
    parser.add_argument("--workers", type=int, default=2)
    options = parser.parse_args()

    asyncio.run(_seed(options.url, options.task_id))

    context = mp.get_context("spawn")
    results: mp.Queue = context.Queue()
    processes = [
        context.Process(target=_claim, args=(options.url, f"worker-{index}", results))
        for index in range(options.workers)
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=30)

    outcomes = [results.get(timeout=5) for _ in processes]
    winners = [item for item in outcomes if item[1] is not None]
    print("outcomes:", outcomes)
    print("winners:", len(winners))
    assert len(winners) == 1, "exactly one process must hold the lease"


if __name__ == "__main__":
    main()
