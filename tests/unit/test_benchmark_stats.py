import json

import pytest

from benchmark.runners.recompute import load_inputs, render_markdown
from benchmark.runners.stats import bootstrap_ci, build_stats


def _record(
    run_id: str,
    *,
    model: str = "deepseek-v4.1-flash",
    family: str = "deepseek",
    harness: str = "h1-basic-v1",
    status: str = "COMPLETED",
    score: float | None = 1.0,
    cost_usd: float | None = None,
    quota_blocked: bool = False,
) -> dict:
    return {
        "run_id": run_id,
        "family": family,
        "requested_model": model,
        "resolved_model_version": "resolved-" + model,
        "harness_version": harness,
        "status": status,
        "score": score,
        "cost_usd": cost_usd,
        "quota_blocked": quota_blocked,
        "failure_kind": "quota" if quota_blocked else None,
        "tokens": {"total": 10},
    }


def test_bootstrap_is_reproducible_and_bounds_are_ordered() -> None:
    values = [0.2, 0.5, 0.8, 1.0, 0.6]
    first = bootstrap_ci(values, n_resamples=1000, seed=42)
    second = bootstrap_ci(values, n_resamples=1000, seed=42)
    assert first == second
    assert first["n"] == 5
    assert first["ci_low"] <= first["mean"] <= first["ci_high"]
    assert first["resamples"] == 1000


def test_bootstrap_with_one_or_zero_observations_has_no_interval() -> None:
    single = bootstrap_ci([0.5], n_resamples=100)
    assert single["mean"] == 0.5
    assert single["ci_low"] is None and single["ci_high"] is None

    empty = bootstrap_ci([], n_resamples=100)
    assert empty["mean"] is None
    assert empty["ci_low"] is None


def test_build_stats_groups_by_model_and_harness_and_sums_cost() -> None:
    records = [
        _record("r1", score=1.0, cost_usd=0.001),
        _record("r2", score=0.5, cost_usd=0.002),
        _record("r3", model="claude-sonnet-5-5", family="claude", score=0.75, cost_usd=0.03),
    ]
    stats = build_stats(records, mode="live", dataset_version="core-v5")
    assert stats["mode"] == "live"
    assert stats["totals"]["runs"] == 3
    assert len(stats["rows"]) == 2

    deepseek = next(row for row in stats["rows"] if row["family"] == "deepseek")
    assert deepseek["n"] == 2
    assert deepseek["success_tasks"] == 2
    assert deepseek["scored"] == 2
    assert deepseek["mean_score"] == 0.75
    assert deepseek["cost_usd"] == 0.003
    assert deepseek["ci_low"] is not None and deepseek["ci_high"] is not None

    claude = next(row for row in stats["rows"] if row["family"] == "claude")
    assert claude["cost_usd"] == 0.03


def test_quota_blocked_runs_are_excluded_from_the_mean() -> None:
    records = [
        _record("r1", score=1.0, cost_usd=0.001),
        _record("r2", status="FAILED", score=None, quota_blocked=True),
    ]
    stats = build_stats(records, mode="live")
    row = stats["rows"][0]
    assert row["scored"] == 1
    assert row["quota_blocked"] == 1
    assert row["mean_score"] == 1.0
    assert stats["totals"]["quota_blocked"] == 1


def test_missing_cost_stays_null_and_mode_must_be_valid() -> None:
    stats = build_stats([_record("r1")], mode="calibration")
    assert stats["rows"][0]["cost_usd"] is None
    with pytest.raises(ValueError, match="mode"):
        build_stats([_record("r1")], mode="demo")


def test_recompute_skips_plan_stats_and_probe_payloads(tmp_path) -> None:
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"plan_digest": "x", "runs": []}), encoding="utf-8")
    stats = tmp_path / "stats.json"
    stats.write_text(json.dumps({"mode": "live", "rows": []}), encoding="utf-8")
    records, _ = load_inputs([plan, stats])
    assert records == []


def test_recompute_loads_raw_payload_and_renders_markdown(tmp_path) -> None:
    payload = {
        "dataset_version": "core-v5",
        "results": [
            _record("r1", score=1.0, cost_usd=0.001),
            _record("r2", score=0.0, cost_usd=0.002),
        ],
    }
    raw = tmp_path / "raw.json"
    raw.write_text(json.dumps(payload), encoding="utf-8")

    records, dataset = load_inputs([raw])
    assert dataset == "core-v5"
    assert len(records) == 2

    stats = build_stats(records, mode="calibration", dataset_version=dataset)
    markdown = render_markdown(stats)
    assert "calibration" in markdown
    assert "95% CI" in markdown
    assert "0.003" in markdown
