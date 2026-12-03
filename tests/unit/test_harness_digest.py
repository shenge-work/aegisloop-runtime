from pathlib import Path

import pytest

from aegisloop.harness.digest import (
    HARNESS_CAPABILITIES,
    capabilities_match,
    harness_descriptor,
    harness_digest,
)


def test_digest_is_stable_and_changes_with_source(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("A = 1\n", encoding="utf-8")
    first = harness_digest(tmp_path)
    assert first == harness_digest(tmp_path)
    assert len(first) == 64

    (tmp_path / "a.py").write_text("A = 2\n", encoding="utf-8")
    assert harness_digest(tmp_path) != first


def test_unknown_version_fails_loudly() -> None:
    with pytest.raises(ValueError):
        harness_descriptor("h9-made-up")


def test_declared_features_must_agree_with_registry() -> None:
    assert capabilities_match("h2-enhanced-v1", {"memory": True, "skills": True})
    assert not capabilities_match("h2-enhanced-v1", {"memory": False})
    assert not capabilities_match("h2-enhanced-v1", {"telepathy": True})
    assert "approval" in HARNESS_CAPABILITIES["h2-enhanced-v1"]


def test_descriptor_carries_a_digest_and_capabilities() -> None:
    descriptor = harness_descriptor("h1-basic-v1")
    assert descriptor["digest"] == harness_digest()
    assert descriptor["capabilities"]["memory"] is False
