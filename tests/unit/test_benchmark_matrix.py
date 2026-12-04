from aegisloop.harness.digest import harness_digest
from benchmark.runners.matrix import MODELS, build_matrix, write_plan

REQUESTED_MODELS = {model["requested_model"] for model in MODELS}


def test_core_v5_matrix_covers_five_models_two_harnesses_three_repeats() -> None:
    from benchmark.cases.core import CORE_CASES

    runs = build_matrix()
    assert len(runs) == len(CORE_CASES) * len(MODELS) * 2 * 3
    assert len({run["run_id"] for run in runs}) == len(runs)
    assert REQUESTED_MODELS == {
        "deepseek-v4.1-flash",
        "deepseek-v4-pro",
        "qwen4-max",
        "kimi-k3",
        "glm-5.2",
    }
    assert {run["harness_version"] for run in runs} == {"h1-basic-v1", "h2-enhanced-v1"}
    assert all(run["provider_native_tools"] is False for run in runs)
    assert all(run["status"] == "PLANNED" for run in runs)
    assert {run["harness_digest"] for run in runs} == {harness_digest()}


def test_every_run_pins_family_provider_requested_and_resolved_version() -> None:
    runs = build_matrix()
    required = {"family", "provider", "requested_model", "resolved_model_version", "parameters"}
    assert all(required <= set(run) for run in runs)
    for model in MODELS:
        matched = [run for run in runs if run["requested_model"] == model["requested_model"]]
        assert matched
        assert all(
            run["resolved_model_version"] == model["resolved_model_version"] for run in matched
        )
        assert all(run["provider"] == "bailian" for run in matched)


def test_kimi_entry_omits_temperature_while_others_keep_thinking_off() -> None:
    by_model = {model["requested_model"]: model for model in MODELS}
    assert by_model["kimi-k3"]["parameters"]["temperature"] is None
    for model in MODELS:
        assert model["parameters"]["enable_thinking"] is False


def test_plan_embeds_harness_identity(tmp_path) -> None:
    payload = write_plan(tmp_path / "plan.json")
    assert payload["harness"]["h2-enhanced-v1"]["digest"] == harness_digest()
    assert payload["harness"]["h2-enhanced-v1"]["capabilities"]["memory"] is True
    assert set(payload["metrics"]) == {"cache_hit_rate", "context_occupancy", "probe"}


def test_matrix_is_reproducible() -> None:
    assert build_matrix() == build_matrix()


def test_plan_declares_the_v5_dataset_and_minimum_grid(tmp_path) -> None:
    payload = write_plan(tmp_path / "plan.json")
    assert payload["dataset_version"] == "core-v5"
    assert payload["grid"]["minimum_grid_runs"] == len(MODELS) * 2 * 10 * 3
    assert payload["run_count"] == len(payload["runs"])
