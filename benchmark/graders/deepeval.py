"""DeepEval judge adapter. Importing this module never imports the runtime."""

import hashlib
import inspect
import json
from typing import Any, Protocol

from benchmark.graders.dataset import cases_checksum  # noqa: F401 - exported for callers
from benchmark.graders.types import JudgeOutput, JudgeTrace, SemanticCase


class GraderError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class JudgeUnavailable(GraderError):
    def __init__(self, message: str) -> None:
        super().__init__("JUDGE_UNAVAILABLE", message)


class Judge(Protocol):
    provider: str
    model: str
    temperature: float

    async def score(
        self, case: SemanticCase, answer: str, prompts: dict[str, str]
    ) -> JudgeOutput: ...


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class DeepEvalJudge:
    """Thin adapter around a fixed DeepEval metric instance.

    The metric is injected so provider/model construction stays outside the grader.
    A missing optional dependency or a judge exception becomes ``grader_error``,
    never a silent 0.0 score.
    """

    def __init__(
        self,
        metric: Any,
        *,
        provider: str,
        model: str,
        temperature: float = 0.0,
    ) -> None:
        self.metric = metric
        self.provider = provider
        self.model = model
        self.temperature = temperature

    async def score(self, case: SemanticCase, answer: str, prompts: dict[str, str]) -> JudgeOutput:
        try:
            from deepeval.test_case import LLMTestCase
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise JudgeUnavailable(
                "deepeval is not installed; install the grader extra to use a real judge"
            ) from exc

        system_prompt = prompts["system"]
        user_prompt = prompts["user"].format(
            input=case.input, expected=case.expected, answer=answer
        )
        test_case = LLMTestCase(
            input=user_prompt,
            actual_output=answer,
            expected_output=case.expected,
            context=[system_prompt],
        )
        try:
            result = self.metric.measure(test_case)
            if inspect.isawaitable(result):
                result = await result
        except Exception as exc:  # noqa: BLE001 - judge failure is data, not a crash
            raise GraderError("JUDGE_CALL_FAILED", f"{type(exc).__name__}: {exc}") from exc

        score = getattr(self.metric, "score", None)
        if score is None:
            raise GraderError("JUDGE_NO_SCORE", "metric did not expose a score")
        score = max(0.0, min(1.0, float(score)))
        reason = str(getattr(self.metric, "reason", ""))
        raw_response = json.dumps(
            {"score": score, "reason": reason, "metric": type(self.metric).__name__},
            ensure_ascii=False,
            sort_keys=True,
        )
        prompt_sha = _sha256(system_prompt + "\n" + user_prompt)
        trace = JudgeTrace(
            provider=self.provider,
            model=self.model,
            temperature=self.temperature,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            prompt_sha256=prompt_sha,
            raw_response=raw_response,
            response_sha256=_sha256(raw_response),
        )
        return JudgeOutput(score=score, reason=reason, trace=trace)


__all__ = ["DeepEvalJudge", "GraderError", "Judge", "JudgeUnavailable"]
