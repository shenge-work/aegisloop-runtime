import argparse
import hashlib
import json
from pathlib import Path

from aegisloop.harness.digest import (
    HARNESS_CAPABILITIES,
    capabilities_match,
    harness_digest,
)
from benchmark.cases.core import cases_for_version

DATASET_VERSION = "core-v5"
V6_DATASET_VERSION = "core-v6"
# Five callable models across four families through the Alibaba Cloud Bailian
# OpenAI-compatible endpoint. The plan pins the requested id and the probe-confirmed
# resolved version; the live run records the provider's actual response model under
# `provider_response_model`, so a version drift is visible and never mixed with the
# planned version. `parameters` carries per-model sampling switches:
# `enable_thinking=False` keeps the relay from paying for hidden reasoning tokens;
# `temperature=None` omits the parameter entirely (kimi-k3 rejects a temperature value).
# `glm-5.2` is the second-round supplement: its 78 runs are a separate batch from the
# first-round 312, and the two rounds are reported in distinct tables.
MODELS = (
    {
        "family": "deepseek",
        "provider": "bailian",
        "requested_model": "deepseek-v4.1-flash",
        "resolved_model_version": "deepseek-v4.1-flash",
        "parameters": {"enable_thinking": False},
    },
    {
        "family": "deepseek",
        "provider": "bailian",
        "requested_model": "deepseek-v4-pro",
        "resolved_model_version": "deepseek-v4-pro",
        "parameters": {"enable_thinking": False},
    },
    {
        "family": "qwen",
        "provider": "bailian",
        "requested_model": "qwen4-max",
        "resolved_model_version": "qwen4-max",
        "parameters": {"enable_thinking": False},
    },
    {
        "family": "moonshot",
        "provider": "bailian",
        "requested_model": "kimi-k3",
        "resolved_model_version": "kimi-k3",
        "parameters": {"enable_thinking": False, "temperature": None},
    },
    {
        "family": "zhipu",
        "provider": "bailian",
        "requested_model": "glm-5.2",
        "resolved_model_version": "glm-5.2",
        "parameters": {"enable_thinking": False},
    },
)
HARNESSES = (
    {
        "harness_version": "h1-basic-v1",
        "features": {"memory": False, "skills": False, "artifact_offload": False},
    },
    {
        "harness_version": "h2-enhanced-v1",
        "features": {"memory": True, "skills": True, "artifact_offload": True},
    },
)


def build_matrix(repetitions: int = 3, dataset_version: str = DATASET_VERSION) -> list[dict]:
    if repetitions < 1:
        raise ValueError("repetitions must be positive")
    cases = cases_for_version(dataset_version)
    digest = harness_digest()
    for harness in HARNESSES:
        version = harness["harness_version"]
        if version not in HARNESS_CAPABILITIES:
            raise ValueError(f"unknown harness version {version!r}")
        if not capabilities_match(version, harness["features"]):
            raise ValueError(f"declared features for {version} do not match the harness registry")
    runs = []
    for case in cases:
        for model in MODELS:
            for harness in HARNESSES:
                for repeat_index in range(1, repetitions + 1):
                    identity = (
                        f"{dataset_version}:{case.id}:{model['requested_model']}:"
                        f"{harness['harness_version']}:{repeat_index}"
                    )
                    run_id = hashlib.sha256(identity.encode()).hexdigest()[:20]
                    runs.append(
                        {
                            "run_id": run_id,
                            "status": "PLANNED",
                            "dataset_version": dataset_version,
                            "case_id": case.id,
                            "suite": case.suite,
                            "repeat_index": repeat_index,
                            "family": model["family"],
                            **model,
                            **harness,
                            "harness_digest": digest,
                            "provider_native_tools": False,
                            "tool_gateway": "default",
                            "budget": {"max_tokens": 60_000, "max_tool_calls": 20},
                        }
                    )
    return runs


def write_plan(
    output: Path,
    repetitions: int = 3,
    dataset_version: str = DATASET_VERSION,
) -> dict:
    runs = build_matrix(repetitions, dataset_version=dataset_version)
    payload = {
        "schema_version": 1,
        "dataset_version": dataset_version,
        "models": [
            {
                "family": model["family"],
                "provider": model["provider"],
                "requested_model": model["requested_model"],
                "resolved_model_version": model["resolved_model_version"],
                "parameters": model["parameters"],
            }
            for model in MODELS
        ],
        "grid": {
            "model_families": len(MODELS),
            "harnesses": len(HARNESSES),
            "cases": len(runs) // (len(MODELS) * len(HARNESSES) * repetitions),
            "repetitions": repetitions,
            "minimum_cases": 10,
            "minimum_grid_runs": len(MODELS) * len(HARNESSES) * 10 * repetitions,
        },
        "harness": {
            harness["harness_version"]: {
                "digest": harness_digest(),
                "capabilities": harness["features"],
            }
            for harness in HARNESSES
        },
        "run_count": len(runs),
        "metrics": {
            "cache_hit_rate": {
                "source": "provider usage prompt_tokens_details.cached_tokens / input_tokens",
                "missing": "null when the provider did not report prompt caching",
            },
            "context_occupancy": {
                "source": "max PROMPT_RENDERED.prompt_chars / BENCH_CONTEXT_WINDOW_CHARS",
                "missing": "null when no prompt was rendered",
            },
            "probe": {
                "source": "first run in the report: tokens, cost, cache and context",
                "missing": "null when the report has no runs",
            },
        },
        "runs": runs,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    payload["plan_digest"] = hashlib.sha256(canonical.encode()).hexdigest()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate the AegisLoop benchmark plan for a dataset version"
    )
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument(
        "--dataset-version",
        choices=(DATASET_VERSION, V6_DATASET_VERSION),
        default=DATASET_VERSION,
    )
    parser.add_argument("--output", type=Path, default=Path("benchmark/results/matrix-plan.json"))
    args = parser.parse_args()
    plan = write_plan(args.output, args.repetitions, dataset_version=args.dataset_version)
    print(f"Wrote {plan['run_count']} planned runs to {args.output}")
    print(f"plan_digest={plan['plan_digest']}")


if __name__ == "__main__":
    main()
