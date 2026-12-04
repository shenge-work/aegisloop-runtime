"""Execute a benchmark plan against a deterministic model and score it honestly.

This is the calibration path: it proves the runner, the result schema, the scorer and
the report. It does not measure model quality, and a PLANNED entry is never counted
as a success.
"""

import argparse
import asyncio
import json
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aegisloop.harness.digest import harness_digest
from benchmark.cases.core import CORE_CASES, BenchmarkCase
from benchmark.runners.aggregate import build_report
from benchmark.runners.matrix import DATASET_VERSION, build_matrix

DEFAULT_OUTPUT = Path("benchmark/results/dev-run.json")
DEFAULT_REPORT = Path("benchmark/reports/dev-run.json")
DEFAULT_MATRIX_REPORT = Path("benchmark/reports/matrix-report.json")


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
    if case.scorer == "constraint_json":
        content = json.dumps({"makespan": 7, "critical_path": ["A", "C"]})
        return [plan, {"type": "final_answer", "content": content, "milestones": milestones}]
    if case.scorer == "arithmetic_json":
        content = json.dumps({"sum": 40, "difference": 20})
        return [plan, {"type": "final_answer", "content": content, "milestones": milestones}]
    if case.scorer == "json_schema":
        content = json.dumps(
            {"title": "Quarterly report", "summary": "All checks passed.", "status": "complete"}
        )
        return [
            plan,
            {
                "type": "final_answer",
                "content": content,
                "milestones": milestones,
            },
        ]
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
    if case.scorer == "constraint_json":
        try:
            parsed = json.loads(responses[-1].get("content", ""))
        except json.JSONDecodeError:
            return 0.0, "final answer is not valid json"
        if set(parsed) != {"makespan", "critical_path"}:
            return 0.0, "json keys do not match makespan/critical_path"
        if parsed.get("makespan") != 7 or parsed.get("critical_path") != ["A", "C"]:
            return 0.0, "makespan must be 7 and critical path A,C"
    if case.scorer == "arithmetic_json":
        try:
            parsed = json.loads(responses[-1].get("content", ""))
        except json.JSONDecodeError:
            return 0.0, "final answer is not valid json"
        if set(parsed) != {"sum", "difference"}:
            return 0.0, "json keys do not match sum/difference"
        if parsed.get("sum") != 40 or parsed.get("difference") != 20:
            return 0.0, "sum must be 40 and difference must be 20"
    if case.scorer == "json_schema":
        try:
            parsed = json.loads(responses[-1].get("content", ""))
        except json.JSONDecodeError:
            return 0.0, "final answer is not valid json"
        expected = {"title", "summary", "status"}
        if set(parsed) != expected:
            return 0.0, "json keys do not match title/summary/status"
        if (
            not str(parsed.get("title") or "").strip()
            or not str(parsed.get("summary") or "").strip()
            or parsed.get("status") != "complete"
        ):
            return 0.0, "title/summary must be non-empty and status must be complete"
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
    started_perf = time.perf_counter()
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
        "latency_ms": round((time.perf_counter() - started_perf) * 1000, 1),
        "tokens": None,
        "cost_usd": None,
        "quota_blocked": False,
        "failure_kind": None,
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
                "family",
                "requested_model",
                "resolved_model_version",
                "harness_version",
                "repeat_index",
            )
        }
        record["commit"] = commit
        record["harness_digest"] = run.get("harness_digest") or harness_digest()
        record["started_at"] = datetime.now(UTC).isoformat()
        attempt_started = time.perf_counter()
        try:
            record.update(await _run_case(cases[run["case_id"]], run))
        except Exception as exc:  # noqa: BLE001 - a failure is a result, not a crash
            record.update(
                {
                    "status": "FAILED",
                    "score": None,
                    "score_reason": f"{type(exc).__name__}: {exc}",
                    "latency_ms": round((time.perf_counter() - attempt_started) * 1000, 1),
                    "tokens": None,
                    "cost_usd": None,
                    "quota_blocked": False,
                    "failure_kind": type(exc).__name__,
                }
            )
        record["finished_at"] = datetime.now(UTC).isoformat()
        results.append(record)
    return {
        "schema_version": 1,
        "commit": commit,
        "dataset_version": DATASET_VERSION,
        "harness_digest": harness_digest(),
        "results": results,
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
    parser.add_argument("--repeat", "--repetitions", dest="repetitions", type=int, default=1)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--matrix-report", type=Path, default=DEFAULT_MATRIX_REPORT)
    args = parser.parse_args()

    plan = build_matrix(repetitions=args.repetitions)
    payload = asyncio.run(execute_plan(plan, commit=current_commit()))
    write_json(args.output, payload)
    planned_total = len(build_matrix(repetitions=max(3, args.repetitions)))
    report = build_report(
        payload,
        planned_total=planned_total,
        result_path=str(args.output),
        note="FakeModel calibration run; it proves the aggregation pipeline, not model quality.",
    )
    write_json(args.report, report)
    write_json(args.matrix_report, report)
    print(f"wrote {args.output}, {args.report} and {args.matrix_report}")


if __name__ == "__main__":
    main()
