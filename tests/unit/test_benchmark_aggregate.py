from benchmark.runners.aggregate import aggregate_cells, build_report, percentile


def _record(
    run_id: str,
    status: str,
    score: float | None,
    *,
    latency_ms: float | None = 100.0,
    quota_blocked: bool = False,
    tokens: dict[str, int] | None = None,
    cost_usd: float | None = None,
    cache_hit_rate: float | None = None,
    cached_input_tokens: int | None = None,
    context_occupancy: float | None = None,
) -> dict:
    return {
        "run_id": run_id,
        "case_id": "case-a",
        "requested_model": "model-a",
        "harness_version": "h2-enhanced-v1",
        "repeat_index": 1,
        "status": status,
        "score": score,
        "latency_ms": latency_ms,
        "quota_blocked": quota_blocked,
        "tokens": tokens,
        "cost_usd": cost_usd,
        "cache_hit_rate": cache_hit_rate,
        "cached_input_tokens": cached_input_tokens,
        "prompt_chars": 100,
        "context_window_chars": 512000,
        "context_occupancy": context_occupancy,
    }


def test_percentile_uses_observed_values() -> None:
    assert percentile([], 50) is None
    assert percentile([10, 20, 30, 40], 50) == 20
    assert percentile([10, 20, 30, 40], 95) == 40
    assert percentile([7], 95) == 7


def test_cell_counts_quota_and_missing_measurements() -> None:
    records = [
        _record("r1", "COMPLETED", 1.0, latency_ms=100, tokens={"total": 10}, cost_usd=0.01),
        _record("r2", "COMPLETED", 0.5, latency_ms=300, tokens={"total": 20}, cost_usd=0.02),
        _record("r3", "INCOMPLETE", 0.75, latency_ms=None),
        _record("r4", "FAILED", None, quota_blocked=True, latency_ms=500),
    ]
    cells = aggregate_cells(records)
    assert len(cells) == 1
    cell = cells[0]
    assert cell["n"] == 4
    assert cell["completed"] == 2
    assert cell["incomplete"] == 1
    assert cell["failed"] == 1
    assert cell["quota_blocked"] == 1
    assert cell["scored"] == 3
    assert cell["mean_score"] == 0.75
    assert cell["p50_latency_ms"] == 300
    assert cell["p95_latency_ms"] == 500
    assert cell["tokens"] == {"input": None, "output": None, "total": 30.0}
    assert cell["cost_usd"] == 0.03
    assert cell["run_ids"] == ["r1", "r2", "r3", "r4"]


def test_cell_without_usage_is_null_not_zero() -> None:
    cell = aggregate_cells([_record("r1", "COMPLETED", 1.0)])[0]
    assert cell["tokens"] == {"input": None, "output": None, "total": None}
    assert cell["cost_usd"] is None


def test_failed_run_is_never_counted_as_a_score() -> None:
    cell = aggregate_cells([_record("r1", "FAILED", 0.0)])[0]
    assert cell["failed"] == 1
    assert cell["scored"] == 0
    assert cell["mean_score"] is None


def test_report_with_only_quota_failures_has_no_mean_score() -> None:
    payload = {
        "commit": "abc",
        "harness_digest": "d" * 64,
        "aborted_reason": "quota",
        "results": [_record("r1", "FAILED", None, quota_blocked=True)],
    }
    report = build_report(payload, planned_total=8)
    assert report["scored"] == 0
    assert report["mean_score"] is None
    assert report["quota_blocked"] == 1
    assert report["planned_unexecuted"] == 7
    assert report["aborted_reason"] == "quota"


def test_report_keeps_run_ids_and_raw_path() -> None:
    payload = {
        "commit": "abc",
        "harness_digest": "d" * 64,
        "results": [_record("r1", "COMPLETED", 1.0)],
    }
    report = build_report(payload, planned_total=4, result_path="results/x.json")
    assert report["completed"] == 1
    assert report["planned_unexecuted"] == 3
    assert report["result_path"] == "results/x.json"
    assert report["runs"][0]["run_id"] == "r1"
    assert report["runs"][0]["raw_result_path"] == "results/x.json"
    assert report["cells"][0]["case_id"] == "case-a"


def test_cost_metrics_are_null_or_weighted_and_probe_keeps_one_run() -> None:
    records = [
        _record(
            "r1",
            "COMPLETED",
            1.0,
            tokens={"input": 100, "output": 20, "total": 120},
            cache_hit_rate=0.4,
            cached_input_tokens=40,
            context_occupancy=0.25,
        ),
        _record(
            "r2",
            "COMPLETED",
            0.5,
            tokens={"input": 50, "output": 10, "total": 60},
            cache_hit_rate=0.2,
            cached_input_tokens=10,
            context_occupancy=0.5,
        ),
        _record("r3", "COMPLETED", None),
    ]
    cell = aggregate_cells(records)[0]
    assert cell["cache_hit_rate"] == 0.3333
    assert cell["context_occupancy"] == 0.5
    report = build_report({"results": records}, planned_total=3)
    assert report["probe"]["run_id"] == "r1"
    assert report["probe"]["cache"]["hit_rate"] == 0.4
    assert report["probe"]["context"]["occupancy"] == 0.25


def test_cost_metrics_are_null_when_no_run_reports_them() -> None:
    report = build_report({"results": [_record("r1", "COMPLETED", 1.0)]}, planned_total=1)
    assert report["cells"][0]["cache_hit_rate"] is None
    assert report["cells"][0]["context_occupancy"] is None
    assert report["probe"]["cache"]["hit_rate"] is None
