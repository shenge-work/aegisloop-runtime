"""录屏管道的纯函数单测：事件格式化、出片规划、manifest 口径。

不连数据库、不起子进程；数据库相关行为由集成测试覆盖。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from demo.recorder.events import format_event_line, summarize_payload
from demo.recorder.manifest import build_manifest
from demo.recorder.permissions import Status, check_permissions
from demo.recorder.render import Clip, build_plans, captions_for, write_srt


def test_summarize_payload_keeps_key_fields_and_truncates_hash() -> None:
    payload = {
        "worker_id": "demo-worker-1",
        "tool": "write_report",
        "artifact_uri": "local://" + "a" * 64 + ".md",
        "sha256": "b" * 64,
        "failure": {"code": "BUDGET_EXHAUSTED", "message": "too many tokens"},
        "noise": "should-not-appear",
    }
    summary = summarize_payload(payload)
    assert summary["worker_id"] == "demo-worker-1"
    assert summary["tool"] == "write_report"
    assert summary["failure"] == "BUDGET_EXHAUSTED"
    assert summary["artifact_uri"] == "local://" + "a" * 64 + ".md"
    assert len(summary["sha256"]) < 64
    assert "noise" not in summary


def test_format_event_line_carries_seq_type_and_fields() -> None:
    payload = {
        "tool": "write_report",
        "artifact_uri": "local://deadbeef.md",
        "sha256": "c" * 64,
    }
    line = format_event_line(7, "TOOL_RESULT_COMMITTED", "9f3a2c18-xxxx", payload)
    assert "[seq  7]" in line
    assert "TOOL_RESULT_COMMITTED" in line
    assert "task=9f3a2c18" in line
    assert "tool=write_report" in line
    assert "artifact_uri=local://deadbeef.md" in line


def _clip(shot: str) -> Clip:
    return Clip(
        path=Path(f"{shot}.mp4"),
        shot=shot,
        sha256=None,
        duration_seconds=10.0,
        width=1920,
        height=1080,
        meta={},
    )


def test_plan_orders_clips_by_shot() -> None:
    clips = [
        _clip(name)
        for name in (
            "approval-gate",
            "normal",
            "external-kill",
            "recovery",
            "cross-tenant",
            "duplicate-effect",
        )
    ]
    plans = build_plans(clips)
    feature = plans["feature"]
    vertical = plans["vertical"]
    assert feature.ready
    assert [clip.shot for clip in feature.segments] == [
        "normal",
        "recovery",
        "external-kill",
        "cross-tenant",
        "duplicate-effect",
        "approval-gate",
    ]
    assert vertical.ready
    assert [clip.shot for clip in vertical.segments] == ["external-kill", "recovery"]
    assert (feature.width, feature.height) == (1920, 1080)
    assert (vertical.width, vertical.height) == (1080, 1920)


def test_plan_marks_missing_shots_not_ready() -> None:
    plans = build_plans([])
    assert plans["feature"].ready is False
    assert "normal" in plans["feature"].missing_shots
    assert plans["vertical"].ready is False


@dataclass(slots=True)
class _Event:
    task_id: str
    event_seq: int


def test_manifest_does_not_fabricate_video_fields(tmp_path: Path) -> None:
    transcript = tmp_path / "transcript.log"
    transcript.write_text("seq 1\n", encoding="utf-8")
    evidence = tmp_path / "five-shots.json"
    evidence.write_text("[]", encoding="utf-8")
    shots = [
        {
            "shot": "normal",
            "event_seqs": [1, 2, 3],
            "model_calls": 3,
            "tool_calls": 2,
            "artifact_matches": True,
        },
        {
            "shot": "recovery",
            "crashed_after_events": 4,
            "final_events": 8,
            "seqs_gap_free": True,
            "state_hash_matches_reference": True,
            "normalized_hash": "h" * 64,
        },
    ]
    kill = {
        "external_signal": "SIGKILL",
        "killed_returncode": -9,
        "events_at_kill": 4,
        "reaped_attempts": 1,
        "final_events": 8,
        "seqs_gap_free": True,
        "state_hash_matches_reference": True,
        "normalized_hash": "k" * 64,
    }
    manifest = build_manifest(
        repo=tmp_path,
        run_id="20261204-test",
        mode="dry-run",
        started_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
        shots=shots,
        kill_shot=kill,
        watched=[_Event("t1", 1), _Event("t1", 2)],
        transcript_path=transcript,
        evidence_paths=[evidence],
        videos=[],
        permission_reports=[],
        commands={"pipeline": "x"},
        footage_dir=None,
    )
    assert manifest["status"] == "dry-run"
    assert manifest["videos"] == []
    assert manifest["verification"]["all_hash_consistent"] is True
    assert manifest["events"]["total_watched"] == 2
    assert manifest["evidence"][0]["sha256"] is not None


def test_captions_carry_real_evidence_numbers() -> None:
    shots = [
        {
            "shot": "normal",
            "event_seqs": [1, 2, 3],
            "model_calls": 3,
            "tool_calls": 2,
            "artifact_matches": True,
        },
    ]
    kill = {"events_at_kill": 4, "final_events": 8, "reaped_attempts": 1}
    captions = captions_for(shots, kill)
    assert "3" in captions["normal"]
    assert "4" in captions["external-kill"] and "8" in captions["external-kill"]


def test_srt_timings_follow_clip_duration(tmp_path: Path) -> None:
    clips = [
        Clip(Path("a.mp4"), "external-kill", None, 5.0, None, None, {}),
        Clip(Path("b.mp4"), "recovery", None, 4.0, None, None, {}),
    ]
    plans = build_plans(clips)
    srt = write_srt(
        plans["vertical"],
        captions_for([], kill={"events_at_kill": 4, "final_events": 8, "reaped_attempts": 1}),
        tmp_path / "v.srt",
    )
    body = srt.read_text(encoding="utf-8")
    assert "00:00:00,000 --> 00:00:05,000" in body
    assert "00:00:05,000 --> 00:00:09,000" in body


def test_permission_reports_have_fixed_order_and_valid_status() -> None:
    reports = check_permissions()
    assert [report.name for report in reports] == ["屏幕录制", "麦克风", "终端自动化"]
    for report in reports:
        assert isinstance(report.status, Status)
        assert report.guidance
