"""A worker killed by SIGKILL from outside is reaped and resumed with no gap."""

import os
import tempfile
from pathlib import Path

import pytest

from demo.external_kill import run

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


async def test_external_sigkill_is_reaped_and_resumed():
    base = Path(tempfile.mkdtemp(prefix="aegisloop-kill-"))
    result = await run(TEST_DATABASE_URL, base)

    assert result["external_signal"] == "SIGKILL"
    assert result["killed_returncode"] == -9
    assert result["events_at_kill"] == 4
    assert result["reaped_attempts"] >= 1
    assert result["final_events"] == 8
    assert result["seqs_gap_free"] is True
    assert result["state_hash_matches_reference"] is True


async def test_external_sigkill_on_long_task_resumes_at_midpoint():
    base = Path(tempfile.mkdtemp(prefix="aegisloop-kill-long-"))
    result = await run(TEST_DATABASE_URL, base, steps=25, pause_after=6)

    assert result["steps"] == 25
    assert result["pause_after"] == 6
    assert result["external_signal"] == "SIGKILL"
    assert result["events_at_kill"] == 7
    assert result["reaped_attempts"] >= 1
    assert result["final_events"] == 30
    assert result["seqs_gap_free"] is True
    assert result["state_hash_matches_reference"] is True
