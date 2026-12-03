import asyncio

from benchmark.cases.core import CORE_CASES
from benchmark.runners.execute import build_report, execute_plan, score_case, sync_platform
from benchmark.runners.matrix import build_matrix


def _plan(limit_models=("deepseek-v4.1-flash",), harnesses=("h1-basic-v1",), repetitions=1):
    plan = build_matrix(repetitions=repetitions)
    return [
        run
        for run in plan
        if run["requested_model"] in limit_models and run["harness_version"] in harnesses
    ]


def test_runner_records_provenance_for_every_run():
    runs = _plan()
    assert len(runs) == len(CORE_CASES)
    payload = asyncio.run(execute_plan(runs, commit="test-commit"))

    assert len(payload["results"]) == len(runs)
    for result in payload["results"]:
        assert result["status"] == "COMPLETED"
        assert result["commit"] == "test-commit"
        assert result["resolved_model_version"]
        assert result["harness_version"] == "h1-basic-v1"
        assert result["score_reason"]
        assert result["trace_id"] == result["run_id"]
        assert result["raw"]["payloads"][0]["trace_id"] == result["trace_id"]
        assert result["raw"]["responses"]
        assert result["event_count"] >= 3
        assert len(result["state_hash"]) == 64


def test_report_never_counts_planned_as_success():
    payload = asyncio.run(execute_plan(_plan(), commit="test-commit"))
    report = build_report(payload, planned_total=len(build_matrix(repetitions=3)))

    assert report["completed"] == len(CORE_CASES)
    assert report["planned_unexecuted"] == len(build_matrix(repetitions=3)) - len(CORE_CASES)
    assert report["success_rate"] == 1.0
    assert "PLANNED" not in str(report)


def test_repeat_is_aggregated_into_case_cells():
    runs = _plan(repetitions=2)
    payload = asyncio.run(execute_plan(runs, commit="test-commit"))
    report = build_report(payload, planned_total=len(build_matrix(repetitions=3)))

    assert len(payload["results"]) == len(CORE_CASES) * 2
    assert len(report["cells"]) == len(CORE_CASES)
    assert all(cell["n"] == 2 for cell in report["cells"])
    assert all(cell["mean_score"] is not None for cell in report["cells"])
    assert all(len(cell["run_ids"]) == 2 for cell in report["cells"])


def test_platform_failure_keeps_raw_results():
    payload = asyncio.run(execute_plan(_plan(repetitions=1), commit="test-commit"))
    before = payload["results"][0]["raw"]

    def broken_sync(_payload):
        raise ConnectionError("platform unreachable")

    status = sync_platform(payload, sync=broken_sync)
    assert status["status"] == "failed"
    assert payload["results"][0]["raw"] == before


def test_scorer_penalises_missing_milestones_and_bad_json():
    case = next(c for c in CORE_CASES if c.scorer == "json_schema")
    good, reason = score_case(
        case,
        [
            {
                "milestones": ["schema_valid"],
                "content": '{"title":"t","summary":"s","status":"complete"}',
            }
        ],
        [],
    )
    assert 0.0 < good < 1.0
    assert "missing" in reason

    bad, reason = score_case(
        case, [{"milestones": list(case.required_milestones), "content": "nope"}], []
    )
    assert bad == 0.0
    assert "json" in reason

    bad_fields, reason = score_case(
        case, [{"milestones": list(case.required_milestones), "content": '{"ok": true}'}], []
    )
    assert bad_fields == 0.0
    assert "keys" in reason
