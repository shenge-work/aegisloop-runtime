"""The demo shots run real worker processes against PostgreSQL, not a simulation."""

import os

import pytest

from demo.scenarios import (
    shot_approval_gate,
    shot_cross_tenant,
    shot_duplicate,
    shot_normal,
    shot_recovery,
)

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


async def test_normal_shot_commits_every_step(tmp_path):
    shot = await shot_normal(TEST_DATABASE_URL, tmp_path)
    assert shot["worker_exit"] == 0
    assert shot["event_seqs"] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert shot["model_calls"] == 3
    assert shot["tool_calls"] == 2
    assert shot["artifact_matches"] is True


async def test_recovery_shot_reaches_the_same_state(tmp_path):
    shot = await shot_recovery(TEST_DATABASE_URL, tmp_path)
    assert shot["crashed_after_events"] == 4
    assert shot["final_events"] == 8
    assert shot["seqs_gap_free"] is True
    assert shot["state_hash_matches_reference"] is True


async def test_cross_tenant_read_is_denied(tmp_path):
    shot = await shot_cross_tenant(TEST_DATABASE_URL, tmp_path)
    assert shot["owner_read"] is True
    assert shot["intruder_denied"] == 2


async def test_duplicate_effect_runs_once(tmp_path):
    shot = await shot_duplicate(TEST_DATABASE_URL, tmp_path)
    assert shot["responses_equal"] is True
    assert shot["attempt_count"] == 1


async def test_unapproved_write_never_executes(tmp_path):
    shot = await shot_approval_gate(TEST_DATABASE_URL, tmp_path)
    assert shot["worker_exit"] == 3
    assert shot["artifact_created"] is False
    assert shot["report_tool_calls"] == 1
