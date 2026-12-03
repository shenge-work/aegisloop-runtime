"""Registered harness versions are a non-empty allowlist."""

import pytest

from aegisloop.core.config import Settings


def test_default_is_h1() -> None:
    settings = Settings(_env_file=None)
    assert settings.harness_versions == ("h1-basic-v1",)


def test_comma_separated_versions_are_trimmed() -> None:
    settings = Settings(_env_file=None, registered_harness_versions=" h1-basic-v1, h2 ")
    assert settings.harness_versions == ("h1-basic-v1", "h2")


def test_empty_allowlist_is_a_startup_error() -> None:
    with pytest.raises(ValueError, match="registered_harness_versions"):
        Settings(_env_file=None, registered_harness_versions=" , ")
