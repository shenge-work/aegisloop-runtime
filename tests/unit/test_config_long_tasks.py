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


def test_step_deadline_sits_above_the_provider_timeout(monkeypatch) -> None:
    monkeypatch.delenv("STEP_TIMEOUT_SECONDS", raising=False)
    settings = Settings(_env_file=None)
    assert settings.step_timeout_seconds > settings.llm_timeout_seconds


def test_a_step_deadline_below_the_provider_timeout_is_rejected() -> None:
    with pytest.raises(ValidationError, match="step timeout"):
        Settings(
            _env_file=None,
            llm_provider="aihubmix",
            llm_timeout_seconds=90,
            step_timeout_seconds=30,
        )
