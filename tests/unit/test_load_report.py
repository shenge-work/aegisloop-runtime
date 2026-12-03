from datetime import datetime, timedelta

import pytest

from scripts.load_two_workers import assert_report, percentile, summarize


def _rows(count: int = 2) -> dict:
    started = datetime(2026, 12, 3, 10, 0, 0)
    task_ids = [f"task-{index}" for index in range(count)]
    tasks = [{"id": task_id, "status": "SUCCEEDED"} for task_id in task_ids]
    events = []
    for index, task_id in enumerate(task_ids):
        created = started + timedelta(seconds=index)
        events.extend(
            [
                {"task_id": task_id, "event_type": "TASK_CREATED", "created_at": created},
                {
                    "task_id": task_id,
                    "event_type": "TASK_STARTED",
                    "created_at": created + timedelta(milliseconds=20),
                },
                {"task_id": task_id, "event_type": "MODEL_RESULT_COMMITTED", "created_at": created},
                {"task_id": task_id, "event_type": "MODEL_RESULT_COMMITTED", "created_at": created},
                {"task_id": task_id, "event_type": "TOOL_RESULT_COMMITTED", "created_at": created},
            ]
        )
    invocations = [{"status": "SUCCEEDED", "attempt_count": 1} for _ in task_ids]
    attempts = [
        {"task_id": task_id, "lease_owner": f"worker-{index}", "status": "COMPLETED"}
        for index, task_id in enumerate(task_ids)
    ]
    return {
        "task_ids": task_ids,
        "tasks": tasks,
        "events": events,
        "invocations": invocations,
        "attempts": attempts,
        "wall_seconds": 0.5,
    }


def _report(rows: dict) -> dict:
    return summarize(**rows)


def test_summarize_and_assert_pass_for_two_owners() -> None:
    report = _report(_rows())

    assert report["statuses"] == {"SUCCEEDED": 2}
    assert report["queue_latency_ms"] == {"p50": 20.0, "p95": 20.0, "max": 20.0}
    assert report["attempts_owners"] == {"worker-0": 1, "worker-1": 1}
    assert_report(report)


def test_assert_rejects_a_tool_that_ran_twice() -> None:
    rows = _rows()
    rows["invocations"][0]["attempt_count"] = 2

    with pytest.raises(SystemExit, match="ran more than once"):
        assert_report(_report(rows))


def test_assert_rejects_a_single_owner() -> None:
    rows = _rows()
    for attempt in rows["attempts"]:
        attempt["lease_owner"] = "worker-0"

    with pytest.raises(SystemExit, match="both worker processes"):
        assert_report(_report(rows))


def test_percentile_uses_nearest_rank() -> None:
    assert percentile([], 0.5) == 0.0
    assert percentile([10.0, 20.0, 30.0], 0.95) == 30.0
