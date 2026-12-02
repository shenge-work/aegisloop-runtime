import pytest
from pydantic import ValidationError

from aegisloop.skills.manifest import SkillBudget, SkillManifest


def test_progressive_disclosure_summary_excludes_body() -> None:
    manifest = SkillManifest(
        id="research-report",
        version="1.0.0",
        description="Create a cited research report",
        entrypoint="skills/research/SKILL.md",
        checksum="sha256:" + "a" * 64,
    )
    summary = manifest.summary()
    assert "entrypoint" not in summary
    assert "tools" not in summary
    assert summary["id"] == "research-report"


def test_checksum_must_be_a_sha256_digest() -> None:
    with pytest.raises(ValidationError):
        SkillManifest(
            id="summarize",
            version="1.0.0",
            description="d",
            entrypoint="e",
            checksum="md5:abc",
        )


def test_budget_lower_bounds_are_enforced() -> None:
    with pytest.raises(ValidationError):
        SkillBudget(max_tool_calls=0)
    with pytest.raises(ValidationError):
        SkillBudget(max_tokens=0)
