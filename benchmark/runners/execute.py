"""Execute a benchmark plan against a deterministic model and score it honestly.

This is the calibration path: it proves the runner, the result schema, the scorer and
the report. It does not measure model quality, and a PLANNED entry is never counted
as a success.
"""

import argparse
import asyncio
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from benchmark.cases.core import CORE_CASES, BenchmarkCase
from benchmark.runners.matrix import build_matrix

DEFAULT_OUTPUT = Path("benchmark/results/dev-run.json")
DEFAULT_REPORT = Path("benchmark/reports/dev-run.json")


def current_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (subprocess.SubprocessError, FileNotFoundError):
        return "unknown"


def script_for(case: BenchmarkCase) -> list[dict[str, Any]]:
    milestones = list(case.required_milestones)
    plan = {"type": "plan", "steps": milestones, "milestones": milestones}
    if case.scorer == "artifact_reference":
        body = "evidence-block " * 600
        return [plan, {"type": "final_answer", "content": body, "milestones": milestones}]
    return [plan, {"type": "final_answer", "content": "done", "milestones": milestones}]


def score_case(
    case: BenchmarkCase, responses: list[dict], payloads: list[dict]
) -> tuple[float, str]:
    required = set(case.required_milestones)
    claimed: set[str] = set()
    for response in responses:
        claimed |= set(response.get("milestones", []))
    missing = required - claimed
    score = (len(required) - len(missing)) / len(required)
    reason = f"{len(required) - len(missing)}/{len(required)} milestones claimed"
    if missing:
        reason += "; missing: " + ", ".join(sorted(missing))
    if case.scorer == "json_schema":
        try:
            json.loads(responses[-1].get("content", ""))
        except json.JSONDecodeError:
            return 0.0, "final answer is not valid json"
    if case.scorer == "artifact_reference" and not any("artifact_uri" in p for p in payloads):
        return 0.0, "no artifact reference in the committed payloads"
    return score, reason


async def _run_case(case: BenchmarkCase, run: dict) -> dict[str, Any]:
    from aegisloop.domain.enums import EventType
    from aegisloop.domain.models import utc_now
    from aegisloop.domain.reducer import apply, empty_state, state_hash
    from aegisloop.execution.fenced import FencedEventStore
    from aegisloop.execution.loop import AgentLoop
    from aegisloop.infrastructure.artifacts import InMemoryArtifactStore
    from aegisloop.infrastructure.models.fake import FakeModelProvider
    from aegisloop.infrastructure.persistence.in_memory import (
        InMemoryAttemptQueue,
        InMemoryEventStore,
    )

    script = script_for(case)
    task_id = f"bench-{run['run_id']}"
    events = InMemoryEventStore()
    queue = InMemoryAttemptQueue()
    artifacts = InMemoryArtifactStore()
    await events.append(
        task_id,
        0,
        EventType.TASK_CREATED,
        {
            "goal": case.goal,
            "harness_version": run["harness_version"],
            "trace_id": run["run_id"],
        },
    )
    state = apply(
        empty_state(task_id), [event async for event in events.stream_after(task_id, 0)][0]
    )
    await queue.enqueue(task_id)
    attempt = await queue.claim("benchmark-runner", now=utc_now(), lease_seconds=60)
    if attempt is None:
        raise RuntimeError("benchmark could not claim an attempt")

    loop = AgentLoop(FencedEventStore(events, queue), FakeModelProvider(script), artifacts)
    for _ in script:
        state = await loop.step(attempt, state, now=utc_now())

    all_payloads = [event.payload async for event in events.stream_after(task_id, 0)]
    payloads = all_payloads[1:]
    score, reason = score_case(case, script, payloads)
    return {
        "status": "COMPLETED",
        "score": round(score, 4),
        "score_reason": reason,
        "event_count": state.last_event_seq,
        "state_hash": state_hash(state),
        "trace_id": run["run_id"],
        "raw": {"responses": script, "payloads": all_payloads, "task_id": task_id},
    }


async def execute_plan(
    plan: list[dict],
    *,
    commit: str,
    cases: dict[str, BenchmarkCase] | None = None,
) -> dict[str, Any]:
    cases = cases or {case.id: case for case in CORE_CASES}
    results: list[dict[str, Any]] = []
    for run in plan:
        record: dict[str, Any] = {
            key: run[key]
            for key in (
                "run_id",
                "case_id",
                "requested_model",
                "resolved_model_version",
                "harness_version",
                "repeat_index",
            )
        }
        record["commit"] = commit
        record["started_at"] = datetime.now(UTC).isoformat()
        try:
            record.update(await _run_case(cases[run["case_id"]], run))
        except Exception as exc:  # noqa: BLE001 - a failure is a result, not a crash
            record.update(
                {"status": "FAILED", "score": 0.0, "score_reason": f"{type(exc).__name__}: {exc}"}
            )
        record["finished_at"] = datetime.now(UTC).isoformat()
        results.append(record)
    return {"schema_version": 1, "commit": commit, "results": results}


def build_report(payload: dict[str, Any], planned_total: int) -> dict[str, Any]:
    results = payload["results"]
    completed = [result for result in results if result["status"] == "COMPLETED"]
    failed = [result for result in results if result["status"] == "FAILED"]
    groups: dict[str, list[float]] = {}
    for result in completed:
        key = f"{result['requested_model']}×{result['harness_version']}"
        groups.setdefault(key, []).append(result["score"])
    return {
        "schema_version": 1,
        "commit": payload["commit"],
        "completed": len(completed),
        "failed": len(failed),
        "planned_unexecuted": max(planned_total - len(results), 0),
        "success_rate": round(len(completed) / len(results), 4) if results else 0.0,
        "mean_score": round(sum(result["score"] for result in completed) / len(completed), 4)
        if completed
        else 0.0,
        "by_configuration": {
            key: {"runs": len(scores), "mean_score": round(sum(scores) / len(scores), 4)}
            for key, scores in groups.items()
        },
        "note": "FakeModel calibration run; it proves the pipeline, not model quality.",
    }


def sync_platform(payload: dict[str, Any], sync=None) -> dict[str, Any]:
    """Raw results are already on disk; a failed upload never invalidates them."""

    if sync is None:
        return {"status": "skipped", "reason": "no evaluation platform credentials configured"}
    try:
        sync(payload)
    except Exception as exc:  # noqa: BLE001 - upload failure is recorded, not raised
        return {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
    return {"status": "synced"}


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", "utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the deterministic benchmark plan")
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()

    plan = build_matrix(repetitions=args.repetitions)
    payload = asyncio.run(execute_plan(plan, commit=current_commit()))
    write_json(args.output, payload)
    write_json(args.report, build_report(payload, planned_total=len(build_matrix(repetitions=3))))
    print(f"wrote {args.output} and {args.report}")


if __name__ == "__main__":
    main()
