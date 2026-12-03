"""Grader contract: judge failures never become a zero score."""

import asyncio

import pytest

from benchmark.graders.dataset import cases_checksum, load_manifest
from benchmark.graders.deepeval import DeepEvalJudge, GraderError, JudgeUnavailable
from benchmark.graders.run import run_semantic_suite
from benchmark.graders.types import JudgeOutput, JudgeTrace, SemanticCase


def _trace(case: SemanticCase, score: float) -> JudgeTrace:
    response = f'{{"score": {score}, "reason": "test"}}'
    return JudgeTrace(
        provider="fixed-provider",
        model="fixed-judge-v1",
        temperature=0.0,
        system_prompt="system",
        user_prompt=f"user {case.id}",
        prompt_sha256="prompt-hash",
        raw_response=response,
        response_sha256="response-hash",
    )


class FakeJudge:
    provider = "fixed-provider"
    model = "fixed-judge-v1"
    temperature = 0.0

    def __init__(self, scores: dict[str, list[float]] | None = None) -> None:
        self.scores = scores or {}
        self.calls: dict[str, int] = {}

    async def score(self, case, answer, prompts):
        self.calls[case.id] = self.calls.get(case.id, 0) + 1
        series = self.scores.get(case.id, [0.8])
        score = series[min(self.calls[case.id] - 1, len(series) - 1)]
        return JudgeOutput(score=score, reason="test", trace=_trace(case, score))


class BrokenJudge(FakeJudge):
    async def score(self, case, answer, prompts):
        raise GraderError("JUDGE_CALL_FAILED", "judge exploded")


def _answers() -> dict[str, str]:
    manifest = load_manifest()
    return {case.id: f"answer for {case.id}" for case in manifest["cases"]}


def test_manifest_has_20_cases_and_stable_checksum() -> None:
    manifest = load_manifest()
    assert len(manifest["cases"]) == 20
    assert manifest["cases_checksum"] == cases_checksum(
        [
            {"id": c.id, "input": c.input, "expected": c.expected, "tags": list(c.tags)}
            for c in manifest["cases"]
        ]
    )
    assert manifest["judge"]["temperature"] == 0.0


def test_grader_errors_are_excluded_from_mean_not_zero() -> None:
    report = asyncio.run(
        run_semantic_suite(_answers(), BrokenJudge(), samples=1, unstable_threshold=0.1)
    )
    summary = report["summary"]
    assert summary["total"] == 20
    assert summary["scored"] == 0
    assert summary["grader_errors"] == 20
    assert summary["mean_score"] is None
    assert summary["error_codes"] == {"JUDGE_CALL_FAILED": 20}
    assert "excluded" in summary["note"]


def test_unstable_judge_is_flagged_and_not_scored() -> None:
    scores = {"state-after-approval": [0.2, 0.9]}
    report = asyncio.run(
        run_semantic_suite(_answers(), FakeJudge(scores), samples=2, unstable_threshold=0.1)
    )
    summary = report["summary"]
    assert summary["judge_unstable"] == 1
    assert summary["scored"] == 19
    assert summary["mean_score"] == 0.8
    assert report["cases"][0]["status"] == "JUDGE_UNSTABLE"
    assert report["cases"][0]["score"] == 0.55


def test_report_keeps_prompt_and_response_hashes() -> None:
    report = asyncio.run(run_semantic_suite(_answers(), FakeJudge(), samples=1))
    first = report["cases"][0]
    assert first["status"] == "SCORED"
    assert first["traces"][0]["prompt_sha256"] == "prompt-hash"
    assert first["traces"][0]["response_sha256"] == "response-hash"
    assert report["dataset_checksum"] == load_manifest()["cases_checksum"]
    assert report["judge"]["model"] == "fixed-judge-v1"


def test_missing_deepeval_is_a_grader_error() -> None:
    judge = DeepEvalJudge(object(), provider="fixed-provider", model="fixed-judge-v1")
    case = load_manifest()["cases"][0]
    with pytest.raises(JudgeUnavailable) as exc:
        asyncio.run(judge.score(case, "answer", {"system": "s", "user": "{input}"}))
    assert exc.value.code == "JUDGE_UNAVAILABLE"


def test_grader_import_does_not_load_runtime_execution() -> None:
    import subprocess
    import sys

    code = (
        "import sys; import benchmark.graders; "
        "assert 'aegisloop.execution' not in sys.modules, sys.modules.keys()"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
