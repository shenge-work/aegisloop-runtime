"""命令行入口：`python -m demo.recorder --mode dry-run|capture`。

流程：授权只读探测 → 真实跑五镜头 + external-kill（后台事件表逐条上屏）→
落 transcript / 证据 JSON / manifest；capture 模式下按真实片段装配正片与竖版。
未取得授权时 capture 模式直接拒绝开录，不绕过系统弹窗。
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from demo.recorder.capture import probe_media
from demo.recorder.manifest import build_manifest, new_run_id, sha256_file, write_manifest
from demo.recorder.permissions import check_permissions
from demo.recorder.pipeline import run_pipeline
from demo.recorder.render import (
    build_plans,
    captions_for,
    concat_command,
    discover_clips,
    write_srt,
)

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = ROOT / "docs" / "evidence" / "raw" / "demo-video"


def _reports_as_dicts() -> list[dict[str, Any]]:
    return [
        {
            "name": report.name,
            "status": report.status.value,
            "detail": report.detail,
            "guidance": report.guidance,
            "ok": report.ok,
        }
        for report in check_permissions()
    ]


def _print_reports(reports: list[dict[str, Any]]) -> None:
    print("==== 授权探测（只读，未触发系统弹窗）====")
    for report in reports:
        flag = "✓" if report["ok"] else "✗"
        print(f"{flag} {report['name']}: {report['status']} — {report['detail']}")
        if not report["ok"]:
            print(f"  → {report['guidance']}")


def _render_videos(
    run_dir: Path,
    mode: str,
    shots: list[dict[str, Any]],
    kill_shot: dict[str, Any],
) -> list[dict[str, Any]]:
    """按真实片段出片；缺片段 / 无 ffmpeg / dry-run 时如实记 skipped。"""
    footage_dir = run_dir / "footage"
    entries: list[dict[str, Any]] = []
    if mode != "capture":
        reason = "dry-run 模式不渲染视频"
        entries.append({"slug": "feature", "status": "skipped", "reason": reason})
        entries.append({"slug": "vertical", "status": "skipped", "reason": reason})
        return entries

    try:
        import imageio_ffmpeg

        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        reason = "未安装 imageio-ffmpeg，无可用 ffmpeg"
        entries.append({"slug": "feature", "status": "skipped", "reason": reason})
        entries.append({"slug": "vertical", "status": "skipped", "reason": reason})
        return entries

    clips_on_disk = discover_clips(footage_dir)
    plans = build_plans(clips_on_disk)
    captions = captions_for(shots, kill_shot)
    for slug, plan in plans.items():
        output = run_dir / f"{slug}.mp4"
        if not plan.ready:
            entries.append(
                {
                    "slug": slug,
                    "status": "skipped",
                    "reason": f"缺少真实片段：{', '.join(plan.missing_shots)}",
                    "missing_shots": plan.missing_shots,
                    "width": plan.width,
                    "height": plan.height,
                }
            )
            continue
        concat_list = run_dir / f"{slug}.concat.txt"
        srt = write_srt(plan, captions, run_dir / f"{slug}.srt")
        command = concat_command(ffmpeg, plan, output, concat_list, srt)
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
        if completed.returncode != 0:
            entries.append(
                {
                    "slug": slug,
                    "status": "skipped",
                    "reason": f"ffmpeg 退出码 {completed.returncode}: {completed.stderr[-300:]}",
                    "width": plan.width,
                    "height": plan.height,
                }
            )
            continue
        probed = probe_media(ffmpeg, output)
        duration = probed.get("duration_seconds")
        target_low, target_high = plan.target_duration
        duration_met = duration is not None and target_low <= float(duration) <= target_high
        entries.append(
            {
                "slug": slug,
                "status": "rendered",
                "path": str(output),
                "sha256": sha256_file(output),
                "width": probed.get("width") or plan.width,
                "height": probed.get("height") or plan.height,
                "duration_seconds": duration,
                "target_duration_seconds": list(plan.target_duration),
                "duration_met": duration_met,
                "source_clips": [clip.path.name for clip in plan.segments],
                "subtitle_srt": str(srt),
                "ffmpeg_command": command,
            }
        )
    return entries


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AegisLoop 演示录屏管道")
    parser.add_argument("--mode", choices=["dry-run", "capture"], default="dry-run")
    parser.add_argument("--url", default=os.environ.get("AEGISLOOP_DATABASE_URL", ""))
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--screen", default="1", help="avfoundation 屏幕设备索引")
    parser.add_argument("--mic", default=None, help="avfoundation 麦克风设备索引；不传则不录声音")
    args = parser.parse_args(argv)

    if not args.url:
        print("缺少数据库连接串：设置 AEGISLOOP_DATABASE_URL 或传 --url", file=sys.stderr)
        return 2

    reports = _reports_as_dicts()
    _print_reports(reports)

    if args.mode == "capture":
        by_name = {report["name"]: report for report in reports}
        screen = by_name.get("屏幕录制")
        if screen is None or not screen["ok"]:
            print("==== 拒绝开录：屏幕录制权限未就绪（未绕过弹窗）====", file=sys.stderr)
            print(f"✗ {screen['guidance'] if screen else '未读到屏幕录制状态'}", file=sys.stderr)
            return 2
        for name, note in (
            ("麦克风", "本次不录麦克风音轨，旁白待授权后补录"),
            ("终端自动化", "管道本身不发送 Apple Event"),
        ):
            other = by_name.get(name)
            if other is not None and not other["ok"]:
                print(f"告警：{name}={other['status']}（{note}），不阻断画面录制")

    run_id = args.run_id or new_run_id()
    run_dir = args.output_dir / run_id

    result = asyncio.run(
        run_pipeline(
            args.url,
            run_id=run_id,
            run_dir=run_dir,
            mode=args.mode,
            screen_device=args.screen,
            mic_device=args.mic,
        )
    )

    videos = _render_videos(run_dir, args.mode, result.shots, result.kill_shot)
    manifest = build_manifest(
        repo=ROOT,
        run_id=run_id,
        mode=args.mode,
        started_at=result.started_at,
        finished_at=result.finished_at,
        shots=result.shots,
        kill_shot=result.kill_shot,
        watched=result.watched,
        transcript_path=result.transcript_path,
        evidence_paths=result.evidence_paths,
        videos=videos,
        permission_reports=reports,
        commands={
            "pipeline": f".venv/bin/python -m demo.recorder --mode {args.mode}",
            "permission_probe": ".venv/bin/python scripts/check_demo_permissions.py",
        },
        footage_dir=run_dir / "footage",
    )
    manifest_path = write_manifest(run_dir, manifest)

    print("==== 产物清单 ====")
    print(f"run_id: {run_id}")
    print(f"transcript: {result.transcript_path}")
    for path in result.evidence_paths:
        print(f"evidence: {path}")
    for video in videos:
        print(f"video[{video['slug']}]: {video['status']} {video.get('path', '')}")
    print(f"manifest: {manifest_path}")
    if manifest["status"] == "dry-run":
        print("状态：dry-run 完成；未生成视频片段，未上传、未外发。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
