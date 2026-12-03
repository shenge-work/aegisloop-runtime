"""Active 429 load: fill the inflight gate, record rejections, then recover.

This runs the real FastAPI app in-process against PostgreSQL. Tasks are created
but no worker is started, so the first ``limit`` tasks stay PENDING and fill the
gate. The remaining concurrent creates must get 429 with ``Retry-After``. We then
cancel the PENDING tasks (they transition straight to CANCELED) and measure how
long until a create is admitted again.

Run only against an isolated development database.
"""

import argparse
import asyncio
import json
import os
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

AUTH = {"Authorization": "Bearer local-dev-token"}


async def _post(
    client: httpx.AsyncClient, index: int, gate: asyncio.Semaphore | None = None
) -> httpx.Response:
    if gate is not None:
        async with gate:
            return await _post(client, index)
    return await client.post(
        "/v1/tasks",
        headers=AUTH,
        json={
            "goal": f"admission load {index}",
            "client_request_id": f"adm-{uuid.uuid4().hex}",
        },
    )


async def _cancel(client: httpx.AsyncClient, task_id: str) -> None:
    response = await client.post(f"/v1/tasks/{task_id}/cancel", headers=AUTH)
    if response.status_code >= 300:
        raise SystemExit(f"cancel {task_id} failed: {response.status_code} {response.text}")


async def run(args: argparse.Namespace) -> int:
    os.environ.update(
        {
            "PERSISTENCE_BACKEND": "postgres",
            "DATABASE_URL": args.database_url,
            "AEGISLOOP_DATABASE_URL": args.database_url,
            "WORKER_MAX_INFLIGHT": str(args.limit),
            "ADMISSION_RETRY_AFTER_SECONDS": str(args.retry_after),
            "REGISTERED_HARNESS_VERSIONS": "h1-basic-v1",
            "OTEL_EXPORTER_OTLP_ENDPOINT": "",
        }
    )
    from aegisloop.api.app import create_app
    from aegisloop.core.config import get_settings

    get_settings.cache_clear()
    app = create_app()
    database = app.state.database
    await database.ping()
    run_id = uuid.uuid4().hex[:8]

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://load.local") as client:
        started = time.perf_counter()
        gate = asyncio.Semaphore(args.concurrency)
        responses = await asyncio.gather(
            *(_post(client, index, gate) for index in range(args.requests))
        )
        wall = time.perf_counter() - started

        accepted = [response for response in responses if response.status_code == 201]
        rejected = [response for response in responses if response.status_code == 429]
        if len(accepted) + len(rejected) != len(responses):
            statuses = sorted({response.status_code for response in responses})
            raise SystemExit(f"unexpected statuses: {statuses}")
        if len(accepted) != args.limit:
            raise SystemExit(
                f"gate admitted {len(accepted)} tasks, expected exactly {args.limit}; "
                "run against an empty isolated database"
            )
        headers = {response.headers.get("Retry-After") for response in rejected}
        if headers != {str(max(1, args.retry_after))}:
            raise SystemExit(f"Retry-After mismatch: {headers}")
        codes = {response.json().get("code") for response in rejected}
        if codes != {"QUEUE_SATURATED"}:
            raise SystemExit(f"structured code mismatch: {codes}")

        task_ids = [response.json()["id"] for response in accepted]
        recovery_started = time.perf_counter()
        for task_id in task_ids:
            await _cancel(client, task_id)
        recovery_attempts = 0
        recovered = None
        while time.perf_counter() - recovery_started <= args.recovery_timeout:
            recovery_attempts += 1
            response = await _post(client, 10_000 + recovery_attempts)
            if response.status_code == 201:
                recovered = response.json()["id"]
                break
            if response.status_code != 429:
                raise SystemExit(f"recovery got {response.status_code}: {response.text}")
            await asyncio.sleep(0.05)
        if recovered is None:
            raise SystemExit("gate did not recover within the timeout")
        recovery_seconds = time.perf_counter() - recovery_started
        await _cancel(client, recovered)

    await database.dispose()
    report: dict[str, Any] = {
        "run_id": run_id,
        "requests": len(responses),
        "concurrency": args.concurrency,
        "limit": args.limit,
        "accepted": len(accepted),
        "rejected": len(rejected),
        "rejection_rate": round(len(rejected) / len(responses), 4),
        "wall_seconds": round(wall, 3),
        "throughput_per_second": round(len(responses) / wall, 1) if wall else 0,
        "retry_after_seconds": max(1, args.retry_after),
        "recovery_seconds": round(recovery_seconds, 3),
        "recovery_attempts": recovery_attempts,
        "generated_at": datetime.now().astimezone().isoformat(),
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")  # noqa: ASYNC240
    print(f"report written to {args.report}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--requests", type=int, default=80)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--limit", type=int, default=4)
    parser.add_argument("--retry-after", type=int, default=5)
    parser.add_argument("--recovery-timeout", type=float, default=5)
    parser.add_argument("--report", default="docs/load-admission.json")
    raise SystemExit(asyncio.run(run(parser.parse_args())))


if __name__ == "__main__":
    main()
