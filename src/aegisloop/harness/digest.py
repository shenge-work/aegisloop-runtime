"""Harness version identity.

A version string alone cannot prove two runs used the same code. Each declared
version carries a digest of the harness source tree plus the capabilities that
version promises. Benchmark plans and reports embed both, so a rerun with a moved
tree is visibly incomparable instead of silently averaged.
"""

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

HARNESS_CAPABILITIES: dict[str, dict[str, bool]] = {
    "h1-basic-v1": {
        "memory": False,
        "skills": False,
        "artifact_offload": False,
        "approval": False,
    },
    "h2-enhanced-v1": {
        "memory": True,
        "skills": True,
        "artifact_offload": True,
        "approval": True,
    },
}

_HARNESS_DIR = Path(__file__).resolve().parent


def harness_digest(root: Path | None = None) -> str:
    """SHA-256 over every ``*.py`` file in the harness package, path included."""

    directory = root or _HARNESS_DIR
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        relative = path.relative_to(directory).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def harness_descriptor(version: str) -> dict[str, Any]:
    capabilities = HARNESS_CAPABILITIES.get(version)
    if capabilities is None:
        raise ValueError(f"unknown harness version {version!r}")
    return {
        "version": version,
        "digest": harness_digest(),
        "capabilities": dict(capabilities),
    }


def digest_for_versions(versions: tuple[str, ...] | list[str]) -> dict[str, str]:
    digest = harness_digest()
    return {version: digest for version in versions}


def capabilities_match(version: str, declared: Mapping[str, Any]) -> bool:
    """Every declared feature must exist in the registry and agree with it.

    Missing keys are allowed: a plan may only declare the switches it turns on.
    Unknown keys are rejected so a typo cannot look like an extra capability.
    """

    expected = HARNESS_CAPABILITIES.get(version)
    if expected is None:
        return False
    for name, value in declared.items():
        if name not in expected or bool(value) != expected[name]:
            return False
    return True


__all__ = [
    "HARNESS_CAPABILITIES",
    "capabilities_match",
    "digest_for_versions",
    "harness_descriptor",
    "harness_digest",
]
