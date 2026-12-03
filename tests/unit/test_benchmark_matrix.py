from aegisloop.harness.digest import harness_digest
from benchmark.runners.matrix import build_matrix, write_plan


def test_first_round_matrix_has_one_hundred_and_eight_controlled_runs() -> None:
    from benchmark.cases.core import CORE_CASES

    runs = build_matrix()
    assert len(runs) == len(CORE_CASES) * 2 * 2 * 3
    assert len({run["run_id"] for run in runs}) == len(runs)
    assert {run["requested_model"] for run in runs} == {
        "deepseek-v4.1-flash",
        "claude-sonnet-5",
    }
    assert {run["harness_version"] for run in runs} == {"h1-basic-v1", "h2-enhanced-v1"}
    assert all(run["provider_native_tools"] is False for run in runs)
    assert all(run["status"] == "PLANNED" for run in runs)
    assert {run["harness_digest"] for run in runs} == {harness_digest()}


def test_plan_embeds_harness_identity(tmp_path) -> None:
    payload = write_plan(tmp_path / "plan.json")
    assert payload["harness"]["h2-enhanced-v1"]["digest"] == harness_digest()
    assert payload["harness"]["h2-enhanced-v1"]["capabilities"]["memory"] is True
    assert set(payload["metrics"]) == {"cache_hit_rate", "context_occupancy", "probe"}


def test_matrix_is_reproducible() -> None:
    assert build_matrix() == build_matrix()


def test_plan_declares_the_v3_case_dataset(tmp_path) -> None:
    payload = write_plan(tmp_path / "plan.json")
    assert payload["dataset_version"] == "core-v3"
