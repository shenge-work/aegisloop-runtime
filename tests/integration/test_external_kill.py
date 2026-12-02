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
    assert result["events_at_kill"] == 3
    assert result["reaped_attempts"] >= 1
    assert result["final_events"] == 6
    assert result["seqs_gap_free"] is True
    assert result["state_hash_matches_reference"] is True
