"""External SIGKILL shot: a worker killed from outside must be reaped and resumed."""

import argparse
import asyncio
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from aegisloop.domain.models import utc_now
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from demo.orchestrator import normalized_hash, prepare_task, read_evidence

ROOT = Path(__file__).resolve().parents[1]


def _command(
    url: str, task_id: str, artifacts: Path, extra: list[str], *, max_model_steps: int
) -> list[str]:
    return [
        sys.executable,
        "-m",
        "demo.worker",
        "--task-id",
        task_id,
        "--dsn",
        url,
        "--artifacts",
        str(artifacts),
        "--max-model-steps",
        str(max_model_steps),
        *extra,
    ]


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{ROOT / 'src'}:{ROOT}"
    return env


def _run_to_completion(
    url: str, task_id: str, artifacts: Path, *, max_model_steps: int
) -> subprocess.CompletedProcess:
    return subprocess.run(
        _command(url, task_id, artifacts, [], max_model_steps=max_model_steps),
        cwd=ROOT,
        env=_env(),
        capture_output=True,
        text=True,
        timeout=120,
    )


def _spawn_paused(
    url: str,
    task_id: str,
    artifacts: Path,
    *,
    pause_after: int,
    lease_seconds: int,
    max_model_steps: int,
):
    return subprocess.Popen(
        _command(
            url,
            task_id,
            artifacts,
            ["--pause-after", str(pause_after), "--lease-seconds", str(lease_seconds)],
            max_model_steps=max_model_steps,
        ),
        cwd=ROOT,
        env=_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


async def _reap(url: str) -> int:
    db = PostgresDatabase(url)
    try:
        return await db.attempt_queue.reap(now=utc_now())
    finally:
        await db.dispose()


WAIT_SECONDS = 30.0


async def _wait_for_events(url: str, task_id: str, count: int) -> dict[str, Any]:
    deadline = time.monotonic() + WAIT_SECONDS
    evidence: dict[str, Any] = {}
    while time.monotonic() < deadline:
        evidence = await read_evidence(url, task_id)
        if len(evidence["seqs"]) >= count:
            return evidence
        await asyncio.sleep(0.2)
    raise AssertionError(f"task {task_id} only reached {len(evidence.get('seqs', []))} events")


async def run(url: str, base: Path, *, steps: int = 3, pause_after: int = 3) -> dict[str, Any]:
    if steps < 3:
        raise ValueError("steps must be at least 3")
    if 1 > pause_after:
        raise ValueError("pause_after must be positive")
    artifacts = base / "artifacts"
    budget = {"max_tokens": steps * 1_000 + 2_000, "max_tool_calls": 4}
    reference = await prepare_task(url, f"kill-ref-{uuid.uuid4().hex[:8]}", budget=budget)
    completed = _run_to_completion(url, reference.id, artifacts, max_model_steps=steps)
    assert completed.returncode == 0, completed.stderr + completed.stdout
    expected_hash = normalized_hash(await read_evidence(url, reference.id))

    task = await prepare_task(url, f"kill-{uuid.uuid4().hex[:8]}", budget=budget)
    proc = _spawn_paused(
        url,
        task.id,
        artifacts,
        pause_after=pause_after,
        lease_seconds=5,
        max_model_steps=steps,
    )
    try:
        partial = await _wait_for_events(url, task.id, pause_after + 1)
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)

    killed_code = proc.returncode
    assert killed_code == -signal.SIGKILL, killed_code
    partial = await read_evidence(url, task.id)
    assert len(partial["seqs"]) == pause_after + 1, partial["seqs"]

    await asyncio.sleep(7)
    reaped = await _reap(url)
    assert reaped >= 1

    restarted = _run_to_completion(url, task.id, artifacts, max_model_steps=steps)
    assert restarted.returncode == 0, restarted.stderr + restarted.stdout
    recovered = await read_evidence(url, task.id)
    expected_events = steps + 5
    assert recovered["seqs"] == list(range(1, expected_events + 1)), recovered["seqs"]
    assert normalized_hash(recovered) == expected_hash

    return {
        "shot": "external-kill",
        "task_id": task.id,
        "steps": steps,
        "pause_after": pause_after,
        "external_signal": "SIGKILL",
        "killed_returncode": killed_code,
        "events_at_kill": len(partial["seqs"]),
        "reaped_attempts": reaped,
        "final_events": len(recovered["seqs"]),
        "seqs_gap_free": True,
        "state_hash_matches_reference": True,
        "normalized_hash": expected_hash,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Kill a demo worker from outside and resume it")
    parser.add_argument("--url", default=os.environ.get("AEGISLOOP_DATABASE_URL", ""))
    parser.add_argument("--base", type=Path, default=Path(".dev/kill-demo"))
    args = parser.parse_args()
    if not args.url:
        sys.exit("AEGISLOOP_DATABASE_URL or --url is required")
    result = asyncio.run(run(args.url, args.base))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
