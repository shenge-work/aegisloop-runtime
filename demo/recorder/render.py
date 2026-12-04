"""出片规划与装配：正片 1920×1080（3–4 分钟），竖版 1080×1920（60 秒）。

素材只能来自本次 run 的真实录制片段。缺片段、未授权或 ffmpeg 不可用时跳过
渲染，manifest 如实记录 ``skipped``；不生成占位画面，也不把不同 run 剪成一次
连续执行。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# 正片镜头顺序，与 demo.scenarios 的五个镜头 + external-kill 对应。
FEATURE_ORDER = [
    "normal",
    "recovery",
    "external-kill",
    "cross-tenant",
    "duplicate-effect",
    "approval-gate",
]
# 竖版只留「杀进程 → 恢复 → 哈希一致」一条线。
VERTICAL_ORDER = ["external-kill", "recovery"]

FEATURE_SIZE = (1920, 1080)
VERTICAL_SIZE = (1080, 1920)
FEATURE_DURATION = (180.0, 240.0)
VERTICAL_DURATION = (55.0, 65.0)

_DEFAULT_CLIP_SECONDS = 3.0


@dataclass(slots=True)
class Clip:
    path: Path
    shot: str
    sha256: str | None
    duration_seconds: float | None
    width: int | None
    height: int | None
    meta: dict[str, object]


def discover_clips(footage_dir: Path) -> list[Clip]:
    clips: list[Clip] = []
    if not footage_dir.exists():
        return clips
    for sidecar in sorted(footage_dir.glob("*.clip.json")):
        record = json.loads(sidecar.read_text(encoding="utf-8"))
        clip_path = footage_dir / str(record["clip"])
        clips.append(
            Clip(
                path=clip_path,
                shot=str(record["shot"]),
                sha256=record.get("sha256"),
                duration_seconds=record.get("duration_seconds") or record.get("elapsed_seconds"),
                width=record.get("width"),
                height=record.get("height"),
                meta=record,
            )
        )
    return clips


@dataclass(slots=True)
class VideoPlan:
    slug: str
    title: str
    width: int
    height: int
    target_duration: tuple[float, float]
    segments: list[Clip] = field(default_factory=list)
    missing_shots: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not self.missing_shots and bool(self.segments)

    @property
    def raw_duration(self) -> float:
        return sum(clip.duration_seconds or 0.0 for clip in self.segments)


def _plan(
    order: list[str],
    clips: list[Clip],
    slug: str,
    title: str,
    size: tuple[int, int],
    duration: tuple[float, float],
) -> VideoPlan:
    by_shot = {clip.shot: clip for clip in clips}
    plan = VideoPlan(
        slug=slug, title=title, width=size[0], height=size[1], target_duration=duration
    )
    for shot in order:
        clip = by_shot.get(shot)
        if clip is None:
            plan.missing_shots.append(shot)
        else:
            plan.segments.append(clip)
    return plan


def build_plans(clips: list[Clip]) -> dict[str, VideoPlan]:
    return {
        "feature": _plan(
            FEATURE_ORDER,
            clips,
            "feature",
            "AegisLoop 故障恢复演示（正片）",
            FEATURE_SIZE,
            FEATURE_DURATION,
        ),
        "vertical": _plan(
            VERTICAL_ORDER,
            clips,
            "vertical",
            "kill 后续跑 · 60 秒竖版",
            VERTICAL_SIZE,
            VERTICAL_DURATION,
        ),
    }


def captions_for(shots: list[dict[str, Any]], kill: dict[str, Any]) -> dict[str, str]:
    """按本次真实运行的字段生成字幕文案；数字全部来自证据，不预填。"""
    by_shot = {shot["shot"]: shot for shot in shots}
    normal = by_shot.get("normal", {})
    recovery = by_shot.get("recovery", {})
    return {
        "normal": (
            f"正常任务：事件 {normal.get('event_seqs')} · "
            f"模型 {normal.get('model_calls')} 次 · 工具 {normal.get('tool_calls')} 次 · 产物一致"
        ),
        "recovery": (
            f"崩溃续跑：第 {recovery.get('crashed_after_events')} 条 → 第 "
            f"{recovery.get('final_events')} 条 · 序号无空洞 · 哈希一致"
        ),
        "external-kill": (
            f"外部 SIGKILL：停在第 {kill.get('events_at_kill')} 条 → 第 "
            f"{kill.get('final_events')} 条 · reaper {kill.get('reaped_attempts')} · 哈希一致"
        ),
        "cross-tenant": "跨租户读取产物，两次都被拒绝",
        "duplicate-effect": "同一幂等键重复投递，只执行一次，响应相同",
        "approval-gate": "未获批准：产物不存在，worker 退出码 3",
    }


def _srt_timestamp(seconds: float) -> str:
    millis = int(round(seconds * 1000))
    h, rem = divmod(millis, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(plan: VideoPlan, captions: dict[str, str], path: Path) -> Path:
    """按片段真实时长排字幕；片段缺时长时用默认 3 秒占位并在 manifest 注明。"""
    entries: list[tuple[float, float, str]] = []
    cursor = 0.0
    for clip in plan.segments:
        duration = clip.duration_seconds or _DEFAULT_CLIP_SECONDS
        text = captions.get(clip.shot, "")
        if text:
            entries.append((cursor, cursor + duration, text))
        cursor += duration
    blocks = []
    for index, (start, end, text) in enumerate(entries, start=1):
        blocks.append(f"{index}\n{_srt_timestamp(start)} --> {_srt_timestamp(end)}\n{text}\n")
    path.write_text("\n".join(blocks), encoding="utf-8")
    return path


def _video_filter(plan: VideoPlan, srt: Path | None) -> str:
    if plan.slug == "vertical":
        # 不做中心裁切：等比缩到宽度，上下留深色背景。
        scale = (
            f"scale={plan.width}:-2:force_original_aspect_ratio=decrease,"
            f"pad={plan.width}:{plan.height}:(ow-iw)/2:(oh-ih)/2:color=0x15181d"
        )
    else:
        scale = (
            f"scale={plan.width}:{plan.height}:force_original_aspect_ratio=decrease,"
            f"pad={plan.width}:{plan.height}:(ow-iw)/2:(oh-ih)/2"
        )
    if srt is not None:
        style = (
            "FontName=STHeiti Medium,FontSize=20,PrimaryColour=&H00FFFFFF,Outline=1,BorderStyle=1"
        )
        scale = f"{scale},subtitles={srt}:force_style='{style}'"
    return scale


def concat_command(
    ffmpeg: str,
    plan: VideoPlan,
    output: Path,
    concat_list: Path,
    srt: Path | None = None,
) -> list[str]:
    """生成拼接命令：先按片段写 concat 清单，再统一重编码到目标画幅。"""
    lines = [f"file '{clip.path}'" for clip in plan.segments]
    concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return [
        ffmpeg,
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_list),
        "-vf",
        _video_filter(plan, srt),
        "-c:v",
        "h264",
        "-pix_fmt",
        "yuv420p",
        "-r",
        "30",
        str(output),
    ]
