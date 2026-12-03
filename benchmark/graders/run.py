"""Run a semantic suite and keep judge failures out of the score mean."""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from benchmark.graders.dataset import DEFAULT_MANIFEST, load_manifest
from benchmark.graders.deepeval import GraderError, Judge, JudgeUnavailable
from benchmark.graders.types import CaseGrade, JudgeTrace, SemanticCase


def build_prompts(manifest: dict, case: SemanticCase, answer: str) -> dict[str, str]:
    return {
        "system": manifest["prompts"]["system"],
        "user": manifest["prompts"]["user"].format(
            input=case.input, expected=case.expected, answer=answer
        ),
    }


def _trace_payload(trace: JudgeTrace) -> dict[str, Any]:
    return {
        "provider": trace.provider,
        "model": trace.model,
        "temperature": trace.temperature,
        "system_prompt": trace.system_prompt,
        "user_prompt": trace.user_prompt,
        "prompt_sha256": trace.prompt_sha256,
        "raw_response": trace.raw_response,
        "response_sha256": trace.response_sha256,
        "input_tokens": trace.input_tokens,
        "output_tokens": trace.output_tokens,
        "latency_ms": trace.latency_ms,
    }


async def grade_case(
    case: SemanticCase,
    answer: str | None,
    judge: Judge,
    manifest: dict,
    *,
    samples: int,
    unstable_threshold: float,
) -> CaseGrade:
    if answer is None:
        return CaseGrade(
            case_id=case.id,
            status="GRADER_ERROR",
            error_code="ANSWER_MISSING",
            reason="no model answer was supplied for this case",
        )
    try:
        outputs = []
        for _ in range(max(1, samples)):
            prompts = build_prompts(manifest, case, answer)
            outputs.append(await judge.score(case, answer, prompts))
    except JudgeUnavailable as exc:
        return CaseGrade(
            case_id=case.id, status="GRADER_ERROR", error_code=exc.code, reason=str(exc)
        )
    except GraderError as exc:
        return CaseGrade(
            case_id=case.id, status="GRADER_ERROR", error_code=exc.code, reason=str(exc)
        )
    except Exception as exc:  # noqa: BLE001 - an unexpected judge bug is still data
        return CaseGrade(
            case_id=case.id,
            status="GRADER_ERROR",
            error_code="GRADER_EXCEPTION",
            reason=f"{type(exc).__name__}: {exc}",
        )

    scores = [output.score for output in outputs]
    traces = [_trace_payload(output.trace) for output in outputs]
    if max(scores) - min(scores) > unstable_threshold:
        return CaseGrade(
            case_id=case.id,
            status="JUDGE_UNSTABLE",
            score=round(sum(scores) / len(scores), 4),
            reason=f"score spread {max(scores) - min(scores):.3f} exceeds {unstable_threshold}",
            traces=traces,
        )
    return CaseGrade(
        case_id=case.id,
        status="SCORED",
        score=round(sum(scores) / len(scores), 4),
        reason=outputs[-1].reason,
        traces=traces,
    )


async def run_semantic_suite(
    answers: dict[str, str],
    judge: Judge,
    *,
    manifest_path: Path | str = DEFAULT_MANIFEST,
    samples: int = 1,
    unstable_threshold: float = 0.1,
) -> dict[str, Any]:
    manifest = load_manifest(manifest_path)
    grades: list[CaseGrade] = []
    for case in manifest["cases"]:
        grades.append(
            await grade_case(
                case,
                answers.get(case.id),
                judge,
                manifest,
                samples=samples,
                unstable_threshold=unstable_threshold,
            )
        )
    return build_report(
        manifest, judge, grades, samples=samples, unstable_threshold=unstable_threshold
    )


def build_report(
    manifest: dict,
    judge: Judge,
    grades: list[CaseGrade],
    *,
    samples: int,
    unstable_threshold: float,
) -> dict[str, Any]:
    scored = [grade for grade in grades if grade.status == "SCORED" and grade.score is not None]
    errors = [grade for grade in grades if grade.status == "GRADER_ERROR"]
    unstable = [grade for grade in grades if grade.status == "JUDGE_UNSTABLE"]
    mean = round(sum(grade.score or 0.0 for grade in scored) / len(scored), 4) if scored else None
    error_codes: dict[str, int] = {}
    for grade in errors:
        error_codes[grade.error_code] = error_codes.get(grade.error_code, 0) + 1
    prompt_hash = grades[0].traces[0]["prompt_sha256"] if grades and grades[0].traces else ""
    return {
        "schema_version": 1,
        "dataset": manifest["name"],
        "dataset_version": manifest["version"],
        "dataset_checksum": manifest["cases_checksum"],
        "judge": {
            "provider": judge.provider,
            "model": judge.model,
            "temperature": judge.temperature,
            "prompt_sha256": prompt_hash,
        },
        "samples": samples,
        "unstable_threshold": unstable_threshold,
        "cases": [
            {
                "case_id": grade.case_id,
                "status": grade.status,
                "score": grade.score,
                "reason": grade.reason,
                "error_code": grade.error_code,
                "traces": grade.traces,
            }
            for grade in grades
        ],
        "summary": {
            "total": len(grades),
            "scored": len(scored),
            "grader_errors": len(errors),
            "judge_unstable": len(unstable),
            "mean_score": mean,
            "error_codes": error_codes,
            "note": (
                "grader_errors and judge_unstable are excluded from mean_score, not scored as 0"
            ),
        },
    }


class UnavailableJudge:
    provider = "unconfigured"
    model = "unconfigured"
    temperature = 0.0

    async def score(self, case: SemanticCase, answer: str, prompts: dict[str, str]):
        raise JudgeUnavailable(
            "no DeepEval metric configured; pass a fixed judge adapter from the runner"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the semantic grader suite")
    parser.add_argument("--answers", type=Path, required=True, help="JSON map: case id -> answer")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--samples", type=int, default=1)
    parser.add_argument("--output", type=Path, default=Path("benchmark/results/semantic.json"))
    args = parser.parse_args()
    answers = json.loads(args.answers.read_text("utf-8"))
    report = asyncio.run(
        run_semantic_suite(
            answers,
            UnavailableJudge(),
            manifest_path=args.manifest,
            samples=args.samples,
        )
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", "utf-8"
    )
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()


__all__ = ["build_report", "build_prompts", "grade_case", "run_semantic_suite"]
