"""The production worker must be able to run a 30-minute task by default."""

import pytest
from pydantic import ValidationError

from aegisloop.core.config import Settings


def test_default_step_cap_covers_thirty_minutes(monkeypatch) -> None:
    monkeypatch.delenv("WORKER_MAX_STEPS", raising=False)
    settings = Settings(_env_file=None)
    assert settings.worker_max_steps >= 40


def test_step_cap_must_be_positive(monkeypatch) -> None:
    monkeypatch.delenv("WORKER_MAX_STEPS", raising=False)
    with pytest.raises(ValidationError, match="worker_max_steps"):
        Settings(_env_file=None, worker_max_steps=0)
