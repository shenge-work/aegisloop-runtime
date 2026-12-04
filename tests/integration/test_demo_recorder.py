"""录屏管道集成测试：真实连 PostgreSQL，跑五镜头 + external-kill，后台事件上屏。

与其他集成测试一致：未设置 ``AEGISLOOP_TEST_DATABASE_URL`` 时跳过，使用独立测试库。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from demo.recorder.pipeline import run_pipeline

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


async def test_pipeline_dry_run_records_events_and_hash_verification(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    result = await run_pipeline(
        TEST_DATABASE_URL,
        run_id="test-dry-run",
        run_dir=run_dir,
        mode="dry-run",
    )

    assert len(result.shots) == 5
    by_shot = {shot["shot"]: shot for shot in result.shots}
    assert by_shot["normal"]["artifact_matches"] is True
    assert by_shot["recovery"]["state_hash_matches_reference"] is True
    assert result.kill_shot["external_signal"] == "SIGKILL"
    assert result.kill_shot["events_at_kill"] == 4
    assert result.kill_shot["final_events"] == 8
    assert result.kill_shot["seqs_gap_free"] is True
    assert result.kill_shot["state_hash_matches_reference"] is True

    # 表现层确实观察到了真实提交的事件，而不是空转。
    assert len(result.watched) > 0
    seqs_by_task: dict[str, list[int]] = {}
    for event in result.watched:
        seqs_by_task.setdefault(event.task_id, []).append(event.event_seq)
    for seqs in seqs_by_task.values():
        assert seqs == list(range(1, len(seqs) + 1))

    transcript = result.transcript_path.read_text(encoding="utf-8")
    assert "校验结论" in transcript
    assert result.kill_shot["normalized_hash"] in transcript

    five_shots = json.loads((run_dir / "five-shots.json").read_text(encoding="utf-8"))
    kill = json.loads((run_dir / "external-kill.json").read_text(encoding="utf-8"))
    assert len(five_shots) == 5
    assert kill["state_hash_matches_reference"] is True

    # dry-run 不产生屏幕片段。
    assert result.clips == []
    assert not (run_dir / "footage").exists()
