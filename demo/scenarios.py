"""The four demo shots: normal, crash recovery, cross-tenant read, duplicate effect."""

import asyncio
import os
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from aegisloop.application.tool_executor import ToolExecutor
from aegisloop.domain.errors import ResourceNotFound
from aegisloop.domain.models import utc_now
from aegisloop.infrastructure.artifacts import LocalArtifactStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.infrastructure.persistence.tool_calls import PostgresToolInvocationStore
from aegisloop.security.identity import IdentityContext
from demo.artifacts import FileScopedArtifactStore
from demo.orchestrator import normalized_hash, prepare_task, read_evidence
from demo.scenario import REPORT, SERVER, analyst, build_gateway, build_server

ROOT = Path(__file__).resolve().parents[1]


def _run_worker(
    url: str,
    task_id: str,
    artifacts: Path,
    *,
    crash_after: int = 0,
    lease_seconds: int = 30,
) -> subprocess.CompletedProcess:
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
        str(lease_seconds),
    ]
    return subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)


async def reap(url: str) -> int:
    db = PostgresDatabase(url)
    try:
        return await db.attempt_queue.reap(now=utc_now())
    finally:
        await db.dispose()


async def shot_normal(url: str, base: Path) -> dict[str, Any]:
    artifacts = base / "artifacts"
    task = await prepare_task(url, f"demo-normal-{uuid.uuid4().hex[:8]}")
    result = _run_worker(url, task.id, artifacts)
    evidence = await read_evidence(url, task.id)

    assert result.returncode == 0, result.stderr + result.stdout
    assert evidence["seqs"] == list(range(1, len(evidence["seqs"]) + 1))
    assert evidence["state"].model_calls == 3
    assert evidence["state"].tool_calls == 2

    store = FileScopedArtifactStore(LocalArtifactStore(artifacts), artifacts.parent / "owners.json")
    uri = evidence["artifact_uris"][0]
    body = await store.get(analyst(), uri)
    assert body.decode("utf-8") == REPORT

    return {
        "shot": "normal",
        "task_id": task.id,
        "worker_exit": result.returncode,
        "event_seqs": evidence["seqs"],
        "model_calls": evidence["state"].model_calls,
        "tool_calls": evidence["state"].tool_calls,
        "artifact_uri": uri,
        "artifact_matches": True,
        "state_hash": evidence["state_hash"],
    }


async def shot_recovery(url: str, base: Path) -> dict[str, Any]:
    artifacts = base / "artifacts"
    reference_task = await prepare_task(url, f"demo-ref-{uuid.uuid4().hex[:8]}")
    assert _run_worker(url, reference_task.id, artifacts).returncode == 0
    reference = await read_evidence(url, reference_task.id)
    expected_hash = normalized_hash(reference)

    task = await prepare_task(url, f"demo-crash-{uuid.uuid4().hex[:8]}")
    crashed = _run_worker(url, task.id, artifacts, crash_after=3, lease_seconds=5)
    assert crashed.returncode == 137, crashed.stdout + crashed.stderr
    partial = await read_evidence(url, task.id)
    # seq 1 is TASK_CREATED; the worker then committed TASK_STARTED plus two work events.
    assert len(partial["seqs"]) == 4

    await asyncio.sleep(6)
    reaped = await reap(url)
    assert reaped >= 1

    restarted = _run_worker(url, task.id, artifacts)
    assert restarted.returncode == 0, restarted.stderr + restarted.stdout
    recovered = await read_evidence(url, task.id)

    assert recovered["seqs"] == list(range(1, len(recovered["seqs"]) + 1))
    assert normalized_hash(recovered) == expected_hash

    return {
        "shot": "recovery",
        "task_id": task.id,
        "crashed_after_events": len(partial["seqs"]),
        "reaped_attempts": reaped,
        "final_events": len(recovered["seqs"]),
        "seqs_gap_free": True,
        "state_hash_matches_reference": True,
        "normalized_hash": expected_hash,
    }


async def shot_cross_tenant(url: str, base: Path) -> dict[str, Any]:
    artifacts = base / "artifacts"
    task = await prepare_task(url, f"demo-acl-{uuid.uuid4().hex[:8]}")
    assert _run_worker(url, task.id, artifacts).returncode == 0
    evidence = await read_evidence(url, task.id)
    uri = evidence["artifact_uris"][0]

    store = FileScopedArtifactStore(LocalArtifactStore(artifacts), artifacts.parent / "owners.json")
    intruder = IdentityContext(
        subject="demo-tenant/demo-intruder",
        tenant_id="demo-tenant",
        user_id="demo-intruder",
        scopes=frozenset({"tools:call"}),
        session_id=None,
        policy_version="demo-policy-v1",
    )

    owner_body = await store.get(analyst(), uri)
    assert owner_body.decode("utf-8") == REPORT

    denied = 0
    for candidate in (uri, "local://" + "0" * 64 + ".md"):
        try:
            await store.get(intruder, candidate)
        except ResourceNotFound:
            denied += 1
    assert denied == 2

    return {
        "shot": "cross-tenant",
        "artifact_uri": uri,
        "owner_read": True,
        "intruder_denied": denied,
        "unknown_uri_denied": True,
    }


async def shot_duplicate(url: str, base: Path) -> dict[str, Any]:
    artifacts = base / "artifacts"
    identity = analyst()
    store = FileScopedArtifactStore(LocalArtifactStore(artifacts), artifacts.parent / "owners.json")
    server = build_server(store, identity)
    db = PostgresDatabase(url)
    try:
        gateway = build_gateway(server, ToolExecutor(PostgresToolInvocationStore(db.sessionmaker)))
        key = f"demo-dup-{uuid.uuid4().hex}"
        first = await gateway.invoke(identity, SERVER, "write_report", {"content": REPORT}, key)
        second = await gateway.invoke(identity, SERVER, "write_report", {"content": REPORT}, key)
        record = await PostgresToolInvocationStore(db.sessionmaker).get(key)
    finally:
        await db.dispose()

    assert first == second
    assert record is not None and record.attempt_count == 1

    return {
        "shot": "duplicate-effect",
        "idempotency_key": key,
        "responses_equal": True,
        "attempt_count": record.attempt_count,
        "artifact_uri": first["content"][0]["json"]["artifact_uri"],
    }


async def shot_approval_gate(url: str, base: Path) -> dict[str, Any]:
    """Without an approved write_report, the worker must stop before the side effect."""
    artifacts = base / "artifacts"
    task = await prepare_task(url, f"demo-gate-{uuid.uuid4().hex[:8]}", approve_write=False)
    blocked = _run_worker(url, task.id, artifacts)
    evidence = await read_evidence(url, task.id)

    assert blocked.returncode == 3, blocked.stdout + blocked.stderr
    assert evidence["artifact_uris"] == []
    assert evidence["state"].tool_calls == 1

    return {
        "shot": "approval-gate",
        "task_id": task.id,
        "worker_exit": blocked.returncode,
        "event_seqs": evidence["seqs"],
        "report_tool_calls": evidence["state"].tool_calls,
        "artifact_created": False,
    }


async def run_all(url: str, base: Path) -> list[dict[str, Any]]:
    shots = []
    shots.append(await shot_normal(url, base))
    shots.append(await shot_recovery(url, base))
    shots.append(await shot_cross_tenant(url, base))
    shots.append(await shot_duplicate(url, base))
    shots.append(await shot_approval_gate(url, base))
    return shots
