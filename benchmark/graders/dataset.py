"""Read-only semantic dataset manifest with a stable checksum."""

import hashlib
import json
from pathlib import Path

from benchmark.graders.types import SemanticCase

DEFAULT_MANIFEST = Path("benchmark/cases/semantic.json")


def canonical_cases(cases: list[dict]) -> str:
    payload = [
        {
            "id": case["id"],
            "input": case["input"],
            "expected": case["expected"],
            "tags": list(case.get("tags", [])),
        }
        for case in cases
    ]
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def cases_checksum(cases: list[dict]) -> str:
    return hashlib.sha256(canonical_cases(cases).encode("utf-8")).hexdigest()


def load_manifest(path: Path | str = DEFAULT_MANIFEST) -> dict:
    payload = json.loads(Path(path).read_text("utf-8"))
    cases = payload["cases"]
    if len(cases) != 20:
        raise ValueError(f"semantic dataset must contain exactly 20 cases, got {len(cases)}")
    checksum = cases_checksum(cases)
    expected = payload.get("cases_checksum")
    if expected and expected != checksum:
        raise ValueError("semantic dataset checksum mismatch")
    parsed = [
        SemanticCase(
            id=case["id"],
            input=case["input"],
            expected=case["expected"],
            tags=tuple(case.get("tags", [])),
            checksum=hashlib.sha256(canonical_cases([case]).encode("utf-8")).hexdigest(),
        )
        for case in cases
    ]
    return {
        "name": payload["name"],
        "version": payload["version"],
        "cases": parsed,
        "cases_checksum": checksum,
        "judge": payload["judge"],
        "prompts": payload["prompts"],
    }


__all__ = ["DEFAULT_MANIFEST", "cases_checksum", "load_manifest"]
