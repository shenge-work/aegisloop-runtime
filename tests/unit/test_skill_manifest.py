from aegisloop.skills.manifest import SkillManifest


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
