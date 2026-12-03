"""Types shared by semantic graders; no runtime imports."""

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class SemanticCase:
    id: str
    input: str
    expected: str
    tags: tuple[str, ...] = ()
    checksum: str = ""


@dataclass(frozen=True, slots=True)
class JudgeTrace:
    provider: str
    model: str
    temperature: float
    system_prompt: str
    user_prompt: str
    prompt_sha256: str
    raw_response: str
    response_sha256: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0


@dataclass(frozen=True, slots=True)
class JudgeOutput:
    score: float
    reason: str
    trace: JudgeTrace


@dataclass(slots=True)
class CaseGrade:
    case_id: str
    status: str
    score: float | None = None
    reason: str = ""
    error_code: str = ""
    traces: list[dict[str, Any]] = field(default_factory=list)


__all__ = ["CaseGrade", "JudgeOutput", "JudgeTrace", "SemanticCase"]
