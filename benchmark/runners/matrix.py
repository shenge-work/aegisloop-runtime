import argparse
import hashlib
import json
from pathlib import Path

from aegisloop.harness.digest import (
    HARNESS_CAPABILITIES,
    capabilities_match,
    harness_digest,
)
from benchmark.cases.core import CORE_CASES

DATASET_VERSION = "core-v1"
MODELS = (
    {
        "provider": "deepseek",
        "requested_model": "deepseek-flash",
        "resolved_model_version": "DeepSeek-V4.1-Flash-1017",
        "parameters": {"thinking": "enabled", "reasoning_effort": "high"},
    },
    {
        "provider": "anthropic",
        "requested_model": "claude-sonnet-5",
        "resolved_model_version": "claude-sonnet-5",
        "parameters": {"effort": "high"},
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


def build_matrix(repetitions: int = 3) -> list[dict]:
    if repetitions < 1:
        raise ValueError("repetitions must be positive")
    digest = harness_digest()
    for harness in HARNESSES:
        version = harness["harness_version"]
        if version not in HARNESS_CAPABILITIES:
            raise ValueError(f"unknown harness version {version!r}")
        if not capabilities_match(version, harness["features"]):
            raise ValueError(f"declared features for {version} do not match the harness registry")
    runs = []
    for case in CORE_CASES:
        for model in MODELS:
            for harness in HARNESSES:
                for repeat_index in range(1, repetitions + 1):
                    identity = (
                        f"{DATASET_VERSION}:{case.id}:{model['requested_model']}:"
                        f"{harness['harness_version']}:{repeat_index}"
                    )
                    run_id = hashlib.sha256(identity.encode()).hexdigest()[:20]
                    runs.append(
                        {
                            "run_id": run_id,
                            "status": "PLANNED",
                            "dataset_version": DATASET_VERSION,
                            "case_id": case.id,
                            "suite": case.suite,
                            "repeat_index": repeat_index,
                            **model,
                            **harness,
                            "harness_digest": digest,
                            "provider_native_tools": False,
                            "tool_gateway": "default",
                            "budget": {"max_tokens": 60_000, "max_tool_calls": 20},
                        }
                    )
    return runs


def write_plan(output: Path, repetitions: int = 3) -> dict:
    runs = build_matrix(repetitions)
    payload = {
        "schema_version": 1,
        "dataset_version": DATASET_VERSION,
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
        description="Generate the first-round AegisLoop benchmark plan"
    )
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--output", type=Path, default=Path("benchmark/results/matrix-plan.json"))
    args = parser.parse_args()
    plan = write_plan(args.output, args.repetitions)
    print(f"Wrote {plan['run_count']} planned runs to {args.output}")
    print(f"plan_digest={plan['plan_digest']}")


if __name__ == "__main__":
    main()
