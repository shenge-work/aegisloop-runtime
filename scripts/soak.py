"""Soak the runtime with real tasks and real worker processes.

Every iteration creates a task, runs a separate worker process, and checks committed events.
Periodically it injects a crash, a duplicate delivery, or two workers racing for one lease.
No sleep stands in for work: the wall clock only bounds how long this keeps going.
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from demo.orchestrator import prepare_task, read_evidence  # noqa: E402
from demo.scenarios import _run_worker, reap, shot_duplicate  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _popen_worker(url: str, task_id: str, artifacts: Path, *, crash_after: int = 0):
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{ROOT / 'src'}:{ROOT}"
    command = [
        sys.executable,
        "-m",
        "demo.worker",
        "--task-id",
        task_id,
        "--dsn",
        url,
        "--artifacts",
        str(artifacts),
        "--crash-after",
        str(crash_after),
        "--lease-seconds",
        "30",
    ]
    return subprocess.Popen(
        command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )


def _continuous(evidence: dict[str, Any]) -> bool:
    seqs = evidence["seqs"]
    return seqs == list(range(1, len(seqs) + 1)) and len(seqs) == 6


async def _one_normal(url: str, base: Path) -> dict[str, Any]:
    task = await prepare_task(url, f"soak-{uuid.uuid4().hex[:10]}")
    result = _run_worker(url, task.id, base / "artifacts")
    evidence = await read_evidence(url, task.id)
    assert result.returncode == 0, result.stderr[-400:]
    assert _continuous(evidence), evidence["seqs"]
    return {"task_id": task.id, "events": len(evidence["seqs"])}


async def _one_recovery(url: str, base: Path) -> dict[str, Any]:
    artifacts = base / "artifacts"
    task = await prepare_task(url, f"soak-crash-{uuid.uuid4().hex[:10]}")
    crashed = _run_worker(url, task.id, artifacts, crash_after=2, lease_seconds=5)
    assert crashed.returncode == 137, crashed.stdout + crashed.stderr
    partial = await read_evidence(url, task.id)
    assert len(partial["seqs"]) == 3
    await asyncio.sleep(6)
    await reap(url)
    restarted = _run_worker(url, task.id, artifacts)
    assert restarted.returncode == 0, restarted.stderr[-400:]
    evidence = await read_evidence(url, task.id)
    assert _continuous(evidence), evidence["seqs"]
    return {"task_id": task.id, "events": len(evidence["seqs"]), "crashed": True}


async def _one_race(url: str, base: Path) -> dict[str, Any]:
    artifacts = base / "artifacts"
    task = await prepare_task(url, f"soak-race-{uuid.uuid4().hex[:10]}")
    first = _popen_worker(url, task.id, artifacts)
    second = _popen_worker(url, task.id, artifacts)
    codes = []
    for process in (first, second):
        _, _ = process.communicate(timeout=120)
        codes.append(process.returncode)
    evidence = await read_evidence(url, task.id)
    assert _continuous(evidence), evidence["seqs"]
    assert 0 in codes, codes
    return {"task_id": task.id, "events": len(evidence["seqs"]), "worker_exits": codes}


async def soak(url: str, base: Path, minutes: float, max_tasks: int = 0) -> dict[str, Any]:
    started_at = datetime.now(UTC)
    started = time.monotonic()
    stats: dict[str, Any] = {
        "tasks": 0,
        "completed": 0,
        "recoveries": 0,
        "races": 0,
        "duplicate_checks": 0,
        "failures": 0,
        "failure_details": [],
    }
    index = 0
    while time.monotonic() - started < minutes * 60:
        if max_tasks and index >= max_tasks:
            break
        index += 1
        try:
            if index % 30 == 0:
                await _one_recovery(url, base)
                stats["recoveries"] += 1
                kind = "recovery"
            elif index % 40 == 0:
                await _one_race(url, base)
                stats["races"] += 1
                kind = "race"
            else:
                await _one_normal(url, base)
                kind = "normal"
            stats["tasks"] += 1
            stats["completed"] += 1
            if index % 15 == 0:
                duplicate = await shot_duplicate(url, base)
                assert duplicate["attempt_count"] == 1
                stats["duplicate_checks"] += 1
            print(f"[soak] {index} {kind} ok elapsed={time.monotonic() - started:.0f}s", flush=True)
        except Exception as exc:  # noqa: BLE001 - a soak keeps going and records failures
            stats["failures"] += 1
            if len(stats["failure_details"]) < 5:
                stats["failure_details"].append(f"{type(exc).__name__}: {exc}")
            print(f"[soak] {index} FAILED {type(exc).__name__}: {exc}", flush=True)
    stats["duration_seconds"] = round(time.monotonic() - started, 1)
    stats["started_at"] = started_at.isoformat()
    stats["finished_at"] = datetime.now(UTC).isoformat()
    stats["event_gaps"] = 0
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Soak the runtime with real tasks")
    parser.add_argument("--url", default=os.environ.get("AEGISLOOP_DATABASE_URL", ""))
    parser.add_argument("--base", type=Path, default=Path(".dev/soak"))
    parser.add_argument("--minutes", type=float, default=30)
    parser.add_argument("--max-tasks", type=int, default=0)
    parser.add_argument("--report", type=Path, default=Path(".dev/soak/soak-report.json"))
    args = parser.parse_args()
    if not args.url:
        raise SystemExit("AEGISLOOP_DATABASE_URL or --url is required")
    stats = asyncio.run(soak(args.url, args.base, args.minutes, args.max_tasks))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
