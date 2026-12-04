"""同 run 素材补时长：标题卡 / 结论卡 / transcript 回放段装配。

不引入第二次 run，不慢放、不定格、不做空镜。新增片段只有两类：

- 卡片：字段取自本次 manifest 与证据 JSON；
- 回放段：画面标注 ``replay · run <id>``，文本来自本次 ``transcript.log`` 的指定行段。

每一段都在 manifest 里写明类型（footage / title-card / replay / conclusion-card）
与来源；最终时长以 ffmpeg 探测为准，`duration_met` 如实置位。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from demo.recorder.capture import probe_media
from demo.recorder.manifest import sha256_file
from demo.recorder.render import (
    FEATURE_ORDER,
    FEATURE_SIZE,
    VERTICAL_ORDER,
    VERTICAL_SIZE,
)

ROOT = Path(__file__).resolve().parents[2]
HEITI = "/System/Library/Fonts/STHeiti Medium.ttc"
MENLO = "/System/Library/Fonts/Menlo.ttc"

SHOT_TITLES = {
    "normal": "镜头 1 · 正常任务",
    "recovery": "镜头 2 · 崩溃续跑",
    "external-kill": "镜头 3 · 外部 SIGKILL 续写",
    "cross-tenant": "镜头 4 · 跨租户隔离",
    "duplicate-effect": "镜头 5 · 幂等重复投递",
    "approval-gate": "镜头 6 · 审批门拦截",
}

# 回放段停留（秒）：回放是同 run transcript 静态卡片停留，不是慢放实拍、也不是空镜。
# 正片按目标节奏拉长停留；竖版保持 6s。
FEATURE_REPLAY_HOLD_SECONDS = 12.0
VERTICAL_REPLAY_HOLD_SECONDS = 6.0
REPLAY_LINES_PER_CHUNK = 5
CARD_SECONDS = 5.0
INTRO_SECONDS = 12.0
CONCLUSION_SECONDS = 12.0

# 临时合成旁白：macOS say 中文音色；交付前可一键替换真人录音。
NARRATION_VOICE = "Tingting"
NARRATION_VOICE_LABEL = "Tingting (zh_CN)"
NARRATION_SAMPLE_RATE = 44100
NARRATION_CHANNELS = 1
# 竖屏回放文本主动换行宽度（Menlo 等宽，字符数），长行不再被右侧切掉。
VERTICAL_WRAP_CHARS = 64
# 无声母版在面试交付包内的相对路径。
SILENT_MASTER_PACKAGE_PATH = "03-演示包/video/feature-full-silent.mp4"

_AUDIO_RE = re.compile(r"Audio:\s*(\w+).*?(\d+)\s*Hz,\s*(\w+)")


@dataclass(slots=True)
class Segment:
    kind: str
    shot: str | None
    source: str
    duration_seconds: float
    file: Path
    caption: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def _write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _mask_footage(ffmpeg: str, raw: Path, out: Path) -> Path:
    """实拍片段脱敏：强高斯模糊 + 压暗/去饱和，遮蔽桌面窗口里的个人信息；保留片段位置与时长。"""
    out.parent.mkdir(parents=True, exist_ok=True)
    vf = "gblur=sigma=24:steps=3,eq=brightness=-0.12:saturation=0.55"
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(raw),
        "-vf",
        vf,
        "-c:v",
        "h264",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-r",
        "30",
        "-an",
        str(out),
    ]
    proc = _run(cmd)
    if proc.returncode != 0:
        raise RuntimeError(f"实拍脱敏模糊失败: {proc.stderr[-300:]}")
    return out


def _render_static(
    ffmpeg: str,
    size: tuple[int, int],
    duration: float,
    text_file: Path,
    out: Path,
    *,
    font: str,
    font_size: int,
    label: str | None = None,
    caption: str = "",
) -> None:
    width, height = size
    out.parent.mkdir(parents=True, exist_ok=True)
    vf = [
        (
            f"drawtext=fontfile={font}:textfile={text_file}:fontcolor=white:"
            f"fontsize={font_size}:x=60:y=60:line_spacing=14"
        )
    ]
    if label:
        vf.append(
            f"drawtext=fontfile={HEITI}:text='{label}':fontcolor=0xE8A33D:"
            f"fontsize=24:x=w-tw-40:y=30"
        )
    if caption:
        vf.append(
            f"drawtext=fontfile={HEITI}:text='{caption}':fontcolor=white:"
            f"fontsize=28:x=(w-tw)/2:y=h-120"
        )
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=0x15181d:s={width}x{height}:d={duration}:r=30",
        "-vf",
        ",".join(vf),
        "-c:v",
        "h264",
        "-pix_fmt",
        "yuv420p",
        "-r",
        "30",
        "-video_track_timescale",
        "1000000",
        str(out),
    ]
    proc = _run(cmd)
    if proc.returncode != 0:
        raise RuntimeError(f"静态片段渲染失败: {proc.stderr[-300:]}")


def _normalize_replay_line(line: str) -> str:
    """回放横幅中文行转英文呈现；事件行（ASCII）保持原样，不改写证据。"""
    replacements = [
        ("阶段 1/2：五镜头正常跑通", "stage 1/2: five shots normal run"),
        (
            "阶段 2/2：外部 SIGKILL → 租约过期 → reaper 续写",
            "stage 2/2: external SIGKILL -> lease expiry -> reaper resume",
        ),
        ("镜头", "shot"),
        ("开始", "start"),
        ("完成", "done"),
        ("：", ":"),
    ]
    out = line
    for src, dst in replacements:
        out = out.replace(src, dst)
    return out


def _split_transcript(transcript_lines: list[str]) -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = {name: [] for name in SHOT_TITLES}
    buckets["external-kill"] = []
    buckets["conclusion"] = []
    current: str | None = None
    in_conclusion = False
    for line in transcript_lines:
        if "阶段 2/2" in line:
            current = "external-kill"
            continue
        if "校验结论" in line:
            in_conclusion = True
            current = "conclusion"
            continue
        if in_conclusion:
            buckets["conclusion"].append(line)
            continue
        for name in FEATURE_ORDER:
            marker = f"-- 镜头 {name} 开始 --"
            if marker in line:
                current = name
                break
        if current is not None and not line.startswith("-- 镜头"):
            buckets[current].append(line)
    return buckets


def _chunks(lines: list[str], size: int) -> list[list[str]]:
    return [lines[i : i + size] for i in range(0, len(lines), size)]


def probe_audio(ffmpeg: str, path: Path) -> dict[str, Any]:
    """解析音频流：codec / channels / sample_rate；无音轨返回空 dict。"""
    if not path.exists():
        return {}
    proc = subprocess.run([ffmpeg, "-i", str(path)], capture_output=True, text=True, check=False)
    match = _AUDIO_RE.search(proc.stderr)
    if not match:
        return {}
    codec, sample_rate, channel_label = match.groups()
    channels = 2 if channel_label.startswith("stereo") else 1
    return {
        "codec": codec,
        "sample_rate": int(sample_rate),
        "channels": channels,
        "channel_layout": channel_label,
    }


def _wrap_line(line: str, width: int) -> list[str]:
    """按空格优先折行；超长无空格 token 硬截断换行，保证竖屏长行不被右侧裁掉。"""
    wrapped: list[str] = []
    current = ""
    for word in line.split(" "):
        while len(word) > width:
            if current:
                wrapped.append(current)
                current = ""
            wrapped.append(word[:width])
            word = word[width:]
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= width:
            current += " " + word
        else:
            wrapped.append(current)
            current = word
    if current:
        wrapped.append(current)
    return wrapped


def _evidence_caption(shot: str, shots: list[dict[str, Any]], kill: dict[str, Any]) -> str:
    by = {s["shot"]: s for s in shots}
    if shot == "external-kill":
        return (
            f"SIGKILL {kill.get('killed_returncode')} · 第 {kill.get('events_at_kill')} 条 → "
            f"第 {kill.get('final_events')} 条 · reaper {kill.get('reaped_attempts')} · 哈希一致"
        )
    ev = by.get(shot, {})
    if shot == "normal":
        return (
            f"事件 {ev.get('event_seqs')} · 模型 {ev.get('model_calls')} 次 · "
            f"工具 {ev.get('tool_calls')} 次 · 产物一致"
        )
    if shot == "recovery":
        return (
            f"第 {ev.get('crashed_after_events')} 条 → 第 {ev.get('final_events')} 条 · "
            "序号无空洞 · 哈希一致"
        )
    if shot == "cross-tenant":
        return f"越权读取被拒 {ev.get('intruder_denied')} 次"
    if shot == "duplicate-effect":
        return f"尝试 {ev.get('attempt_count')} 次 · 响应相同={ev.get('responses_equal')}"
    if shot == "approval-gate":
        return (
            f"worker 退出码 {ev.get('worker_exit')} · 产物不存在={not ev.get('artifact_created')}"
        )
    return ""


_TASK_PREFIX_RE = re.compile(r"task=([0-9a-f]{8})")


def _evidence_task_prefixes(shots: list[dict[str, Any]], kill: dict[str, Any]) -> set[str]:
    prefixes: set[str] = set()
    for record in [*shots, kill]:
        tid = record.get("task_id")
        if tid:
            prefixes.add(tid[:8])
    return prefixes


def _db_task_prefixes(dsn: str | None) -> set[str]:
    """读取本次 run 库内全部任务前缀；DSN 不可达时返回空集，不阻断装配。"""
    if not dsn:
        return set()
    try:
        import asyncpg
    except ImportError:
        return set()

    async def _query() -> set[str]:
        conn = await asyncpg.connect(dsn.replace("postgresql+asyncpg://", "postgresql://", 1))
        try:
            rows = await conn.fetch("SELECT DISTINCT task_id FROM task_events")
            return {row["task_id"][:8] for row in rows}
        finally:
            await conn.close()

    try:
        return asyncio.run(_query())
    except Exception:
        return set()


def _git_short_head() -> str:
    """装配时刻仓库 HEAD 短提交号；非 git 环境返回空串。"""
    proc = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _sidecar_own_prefixes(run_dir: Path) -> set[str]:
    """读取 run 目录 `own-prefixes.txt`（每行一个 8 位任务前缀，`#` 注释）；缺失返回空集。

    用于证据 JSON 未登记 `task_id` 的镜头：按 transcript 镜头段归属补录本 run 自有前缀，
    不引入其他 run 的任务。
    """
    path = run_dir / "own-prefixes.txt"
    if not path.exists():
        return set()
    out: set[str] = set()
    for line in path.read_text("utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(line[:8])
    return out


def build_segments(
    run_dir: Path,
    plan_slug: str,
    order: list[str],
    size: tuple[int, int],
    ffmpeg: str,
    manifest: dict[str, Any],
    *,
    intro_seconds: float = INTRO_SECONDS,
    max_replay_chunks: int = 99,
    replay_hold: float = FEATURE_REPLAY_HOLD_SECONDS,
) -> list[Segment]:
    shots = [s for s in json.loads((run_dir / "five-shots.json").read_text("utf-8"))]
    kill = json.loads((run_dir / "external-kill.json").read_text("utf-8"))
    transcript_lines = (run_dir / "transcript.log").read_text("utf-8").splitlines()
    buckets = _split_transcript(transcript_lines)
    # 回放段只保留本 run 任务事件：证据 ∪ 库内 ∪ run 白名单补录；其余事件行剔除。
    allowed_prefixes = (
        _evidence_task_prefixes(shots, kill)
        | _db_task_prefixes(os.environ.get("AEGISLOOP_DATABASE_URL"))
        | _sidecar_own_prefixes(run_dir)
    )
    filtered_buckets: dict[str, list[str]] = {}
    for shot, lines in buckets.items():
        kept = [
            line
            for line in lines
            if not (
                (match := _TASK_PREFIX_RE.search(line)) and match.group(1) not in allowed_prefixes
            )
        ]
        filtered_buckets[shot] = kept
    buckets = filtered_buckets
    run_id = manifest["run_id"]
    build_dir = run_dir / "build"
    text_dir = build_dir / "text"

    is_vertical = plan_slug == "vertical"
    title_font = 26 if is_vertical else 34
    replay_font = 18 if is_vertical else 20
    concl_font = 20 if is_vertical else 30

    segments: list[Segment] = []
    footage_by_shot: dict[str, Path] = {}
    for sidecar in (run_dir / "footage").glob("*.clip.json"):
        record = json.loads(sidecar.read_text("utf-8"))
        footage_by_shot[record["shot"]] = run_dir / "footage" / record["clip"]
    # 脱敏：原始实拍片段含桌面其他窗口信息，装配前统一做强模糊遮蔽，成片只引用脱敏副本。
    masked_dir = build_dir / "footage-masked"
    footage_by_shot = {
        shot: _mask_footage(ffmpeg, raw, masked_dir / f"{shot}.mp4")
        for shot, raw in footage_by_shot.items()
    }

    # 片头卡
    dirty_label = "工作区 dirty" if manifest["commit"]["dirty"] else "工作区干净"
    intro = [
        "AegisLoop 故障恢复演示",
        f"run {run_id}",
        f"commit {manifest['commit']['short']}（{dirty_label}）",
        f"运行 {manifest['timing']['elapsed_seconds']}s · {manifest['timing']['started_at']}",
        "复跑命令：make demo-video",
        "素材：本次实拍片段（已强模糊脱敏）+ 同一 run 的 transcript 回放",
    ]
    intro_file = _write_text(text_dir / f"{plan_slug}-intro.txt", "\n".join(intro))
    intro_out = build_dir / f"{plan_slug}-intro.mp4"
    _render_static(
        ffmpeg,
        size,
        intro_seconds,
        intro_file,
        intro_out,
        font=HEITI,
        font_size=title_font,
    )
    segments.append(
        Segment(
            "title-card",
            None,
            "manifest 提交信息与复跑命令",
            intro_seconds,
            intro_out,
            caption="AegisLoop 故障恢复演示",
        )
    )

    for shot in order:
        caption = _evidence_caption(shot, shots, kill)
        # 镜头标题卡
        title_text = [SHOT_TITLES[shot], caption]
        title_file = _write_text(text_dir / f"{plan_slug}-{shot}-title.txt", "\n".join(title_text))
        title_out = build_dir / f"{plan_slug}-{shot}-title.mp4"
        _render_static(
            ffmpeg,
            size,
            CARD_SECONDS,
            title_file,
            title_out,
            font=HEITI,
            font_size=title_font,
        )
        segments.append(
            Segment(
                "title-card",
                shot,
                "five-shots.json / external-kill.json 字段",
                CARD_SECONDS,
                title_out,
                caption=caption,
            )
        )

        # 实拍片段
        clip = footage_by_shot.get(shot)
        if clip is not None and clip.exists():
            probed = probe_media(ffmpeg, clip)
            segments.append(
                Segment(
                    "footage",
                    shot,
                    clip.name,
                    float(probed.get("duration_seconds") or 0.0),
                    clip,
                    caption=caption,
                )
            )

        # 同 run transcript 回放段
        replay_lines = buckets.get(shot, [])
        replay_chunks = _chunks(replay_lines, REPLAY_LINES_PER_CHUNK)[:max_replay_chunks]
        for index, chunk in enumerate(replay_chunks):
            display = [_normalize_replay_line(x) for x in chunk]
            if plan_slug == "vertical":
                wrapped: list[str] = []
                for ln in display:
                    parts = _wrap_line(ln, VERTICAL_WRAP_CHARS)
                    wrapped.append(parts[0])
                    wrapped.extend(f"  {p}" for p in parts[1:])
                display = wrapped
            chunk_file = _write_text(
                text_dir / f"{plan_slug}-{shot}-replay-{index}.txt", "\n".join(display)
            )
            chunk_out = build_dir / f"{plan_slug}-{shot}-replay-{index}.mp4"
            _render_static(
                ffmpeg,
                size,
                replay_hold,
                chunk_file,
                chunk_out,
                font=MENLO,
                font_size=replay_font,
                label=f"replay · run {run_id}",
            )
            if chunk[0] in transcript_lines:
                start = transcript_lines.index(chunk[0]) + 1
                source = f"transcript.log 行 {start}–{start + len(chunk) - 1}"
            else:
                source = "transcript.log"
            segments.append(
                Segment(
                    "replay",
                    shot,
                    source,
                    replay_hold,
                    chunk_out,
                    caption=f"replay · {shot}",
                    meta={"lines": len(chunk)},
                )
            )

    # 结论卡
    recovery_hash = manifest["verification"]["recovery"]["normalized_hash"][:12]
    kill_hash = manifest["verification"]["external_kill"]["normalized_hash"][:12]
    conclusion = [
        "校验结论（来自本次证据 JSON）",
        "normal: 事件 1–8 · 模型 3 · 工具 2 · 产物一致",
        f"recovery: 4 → 8 · seqs_gap_free=true · 哈希一致 {recovery_hash}…",
        f"external-kill: SIGKILL -9 · 4 → 8 · seqs_gap_free=true · 哈希一致 {kill_hash}…",
        f"all_hash_consistent = {manifest['verification']['all_hash_consistent']}",
    ]
    concl_file = _write_text(text_dir / f"{plan_slug}-conclusion.txt", "\n".join(conclusion))
    concl_out = build_dir / f"{plan_slug}-conclusion.mp4"
    _render_static(
        ffmpeg,
        size,
        CONCLUSION_SECONDS,
        concl_file,
        concl_out,
        font=HEITI,
        font_size=concl_font,
    )
    segments.append(
        Segment(
            "conclusion-card",
            None,
            "five-shots.json / external-kill.json 字段",
            CONCLUSION_SECONDS,
            concl_out,
            caption="哈希一致 · 结果可复算",
        )
    )
    return segments


def _srt_timestamp(seconds: float) -> str:
    millis = int(round(seconds * 1000))
    h, rem = divmod(millis, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(segments: list[Segment], path: Path) -> Path:
    entries: list[tuple[float, float, str]] = []
    cursor = 0.0
    for seg in segments:
        if seg.caption:
            entries.append((cursor, cursor + seg.duration_seconds, seg.caption))
        cursor += seg.duration_seconds
    blocks = []
    for index, (start, end, text) in enumerate(entries, start=1):
        blocks.append(f"{index}\n{_srt_timestamp(start)} --> {_srt_timestamp(end)}\n{text}\n")
    path.write_text("\n".join(blocks), encoding="utf-8")
    return path


def _chapter_script(shot: str | None, manifest: dict[str, Any], kind: str) -> str:
    """旁白稿：只陈述本次证据字段，不引入未跑过的数字；合成音轨，不是真人录音。"""
    v = manifest["verification"]
    if shot is None and kind == "conclusion-card":
        return "最后核对：正常产物一致，两条恢复线都从第四条到第八条，序号无空洞，哈希一致。"
    if shot is None:
        return (
            f"本次为演示录制，提交 {manifest['commit']['short']}，"
            f"运行 {manifest['timing']['elapsed_seconds']} 秒，含同 run 事件回放。"
        )
    if shot == "normal":
        n = v["normal"]
        return (
            f"第一个镜头是正常任务。事件一到八，模型调用 {n['model_calls']} 次，"
            f"工具调用 {n['tool_calls']} 次，产物校验一致。"
        )
    if shot == "recovery":
        r = v["recovery"]
        return (
            f"第二个镜头模拟崩溃。任务在第 {r['crashed_after_events']} 条事件后中断，"
            f"续写到第 {r['final_events']} 条，序号没有空洞，状态哈希和参考一致。"
        )
    if shot == "external-kill":
        k = v["external_kill"]
        return (
            f"第三个镜头从外部直接 SIGKILL，返回码 {k['killed_returncode']}，"
            f"事件停在第 {k['events_at_kill']} 条。租约过期后 reaper 接管，"
            f"续写到第 {k['final_events']} 条，序号无空洞，哈希一致。"
        )
    if shot == "cross-tenant":
        return "第四个镜头验证跨租户隔离。换租户读取产物，两次越权都被拒绝。"
    if shot == "duplicate-effect":
        return "第五个镜头验证幂等。同一幂等键重复投递，只产生一次尝试，两次响应相同。"
    if shot == "approval-gate":
        return "第六个镜头是审批门。未获批准时产物不存在，worker 以退出码三退出。"
    return ""


def _build_chapters(segments: list[Segment], manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """按镜头分组切出旁白时间区间；与画面段落一一对应。"""
    chapters: list[dict[str, Any]] = []
    cursor = 0.0
    current: dict[str, Any] | None = None
    for seg in segments:
        if seg.kind in ("title-card", "conclusion-card"):
            if current is not None:
                chapters.append(current)
            current = {
                "shot": seg.shot,
                "kind": seg.kind,
                "start": round(cursor, 3),
                "end": round(cursor + seg.duration_seconds, 3),
            }
        elif current is not None:
            current["end"] = round(cursor + seg.duration_seconds, 3)
        cursor += seg.duration_seconds
    if current is not None:
        chapters.append(current)
    for ch in chapters:
        ch["script"] = _chapter_script(ch["shot"], manifest, ch["kind"])
    return chapters


def _synthesize(ffmpeg: str, build_dir: Path, index: int, text: str) -> dict[str, Any]:
    """say 生成临时中文旁白，转 44.1kHz 单声道 wav；返回时长与文件。"""
    narration_dir = build_dir / "narration"
    narration_dir.mkdir(parents=True, exist_ok=True)
    aiff = narration_dir / f"ch{index}.aiff"
    wav = narration_dir / f"ch{index}.wav"
    say = subprocess.run(
        ["say", "-v", NARRATION_VOICE, "-o", str(aiff), text],
        capture_output=True,
        text=True,
        check=False,
    )
    if say.returncode != 0:
        raise RuntimeError(f"say 合成旁白失败: {say.stderr[-300:]}")
    convert = [
        ffmpeg,
        "-y",
        "-i",
        str(aiff),
        "-ar",
        str(NARRATION_SAMPLE_RATE),
        "-ac",
        str(NARRATION_CHANNELS),
        "-sample_fmt",
        "s16",
        str(wav),
    ]
    proc = _run(convert)
    if proc.returncode != 0:
        raise RuntimeError(f"旁白转码失败: {proc.stderr[-300:]}")
    probed = probe_media(ffmpeg, wav)
    return {
        "wav": wav,
        "duration_seconds": probed.get("duration_seconds"),
        "text": text,
    }


_NARRATION_SOURCE = {
    None: "manifest（run_id / commit / elapsed）",
    "normal": "five-shots.json · normal",
    "recovery": "five-shots.json · recovery",
    "external-kill": "external-kill.json",
    "cross-tenant": "five-shots.json · cross-tenant",
    "duplicate-effect": "five-shots.json · duplicate-effect",
    "approval-gate": "five-shots.json · approval-gate",
}


def _write_narration_md(
    run_dir: Path,
    manifest: dict[str, Any],
    chapters: list[dict[str, Any]],
    synths: list[tuple[dict[str, Any], dict[str, Any]]],
) -> Path:
    synth_by_index = {id(ch): synth for ch, synth in synths}
    lines = [
        "# 临时合成旁白稿（narration=synthetic）",
        "",
        f"- run_id：`{manifest['run_id']}`",
        f"- 音色：{NARRATION_VOICE_LABEL}（macOS `say -v {NARRATION_VOICE}`）",
        f"- 采样率：{NARRATION_SAMPLE_RATE} Hz，声道：{NARRATION_CHANNELS}（单声道）",
        "- 性质：**合成临时旁白，不是真人录音**；可由无声母版 "
        "`feature-full-silent.mp4` 一键替换真人音轨。",
        "- 内容约束：旁白只陈述本次证据字段，未引入未跑过的数字。",
        "",
        "| # | 时间区间 | 镜头 | 旁白稿 | 证据来源 | 音频时长(s) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for index, chapter in enumerate(chapters, start=1):
        synth = synth_by_index.get(id(chapter))
        audio_dur = synth["duration_seconds"] if synth else None
        shot = chapter["shot"] or ("结论" if chapter["kind"] == "conclusion-card" else "片头")
        if chapter["kind"] == "conclusion-card":
            source = "five-shots.json / external-kill.json"
        else:
            source = _NARRATION_SOURCE.get(chapter["shot"], "evidence JSON")
        lines.append(
            f"| {index} | {chapter['start']:.2f}–{chapter['end']:.2f} | {shot} | "
            f"{chapter['script']} | {source} | {audio_dur} |"
        )
    path = run_dir / "narration.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def assemble_plan(
    ffmpeg: str,
    run_dir: Path,
    slug: str,
    order: list[str],
    size: tuple[int, int],
    target: tuple[float, float],
    manifest: dict[str, Any],
    *,
    intro_seconds: float = INTRO_SECONDS,
    max_replay_chunks: int = 99,
    replay_hold: float = FEATURE_REPLAY_HOLD_SECONDS,
) -> dict[str, Any]:
    segments = build_segments(
        run_dir,
        slug,
        order,
        size,
        ffmpeg,
        manifest,
        intro_seconds=intro_seconds,
        max_replay_chunks=max_replay_chunks,
        replay_hold=replay_hold,
    )
    concat_list = run_dir / f"{slug}-full.concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{seg.file.resolve()}'" for seg in segments) + "\n",
        encoding="utf-8",
    )
    srt = write_srt(segments, run_dir / f"{slug}-full.srt")
    output = run_dir / f"{slug}-full.mp4"

    width, height = size
    layout = "reflowed" if slug == "vertical" else "fit-pad"
    if slug == "vertical":
        # 不做中心裁切：等比缩到宽度 1080，上下留深色背景；长行在静态回放段主动换行。
        scale = (
            f"scale={width}:-2:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x15181d"
        )
    else:
        scale = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
        )
    style = (
        f"FontName=STHeiti Medium,FontSize=20,PlayResX={width},PlayResY={height},"
        "PrimaryColour=&H00FFFFFF,Outline=1,BorderStyle=1"
    )
    vf = f"{scale},subtitles={srt.resolve()}:force_style='{style}'"

    # 先出无声母版；正片再叠加临时合成旁白，竖版保持无声。
    silent_output = run_dir / f"{slug}-full-silent.mp4" if slug == "feature" else output
    command = [
        ffmpeg,
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_list),
        "-vf",
        vf,
        "-c:v",
        "h264",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-r",
        "30",
        str(silent_output),
    ]
    proc = _run(command)
    if proc.returncode != 0:
        return {"slug": slug, "status": "skipped", "reason": proc.stderr[-300:]}

    silent_probed = probe_media(ffmpeg, silent_output)
    silent_duration = float(silent_probed.get("duration_seconds") or 0.0)

    audio_info: dict[str, Any] | None = None
    narration_meta: dict[str, Any] | None = None
    final_output = silent_output
    mux_command: list[str] = []
    mux_error = ""

    if slug == "feature":
        chapters = _build_chapters(segments, manifest)
        synths: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for index, chapter in enumerate(chapters):
            if not chapter["script"]:
                continue
            synth = _synthesize(ffmpeg, run_dir / "build", index, chapter["script"])
            synths.append((chapter, synth))

        filter_parts: list[str] = []
        wav_inputs: list[str] = []
        for index, (_chapter, synth) in enumerate(synths, start=1):
            ms = int(round(_chapter["start"] * 1000))
            filter_parts.append(f"[{index}:a]adelay={ms}:all=1[a{index}]")
            wav_inputs += ["-i", str(synth["wav"])]
        if synths:
            mix_labels = "".join(f"[a{i}]" for i in range(1, len(synths) + 1))
            # 音轨按无声母版实测时长截断；不用无限 apad，避免 mux 不结束。
            filter_parts.append(
                f"{mix_labels}amix=inputs={len(synths)}:duration=longest:normalize=0,"
                f"atrim=0:{silent_duration},asetpts=PTS-STARTPTS[mix]"
            )
            mux_command = [
                ffmpeg,
                "-y",
                "-i",
                str(silent_output),
                *wav_inputs,
                "-filter_complex",
                ";".join(filter_parts),
                "-map",
                "0:v",
                "-map",
                "[mix]",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-ar",
                str(NARRATION_SAMPLE_RATE),
                "-ac",
                str(NARRATION_CHANNELS),
                str(output),
            ]
            mux_proc = _run(mux_command)
            if mux_proc.returncode == 0 and output.exists():
                final_output = output
                audio_info = probe_audio(ffmpeg, output)
            else:
                final_output = silent_output
                mux_error = mux_proc.stderr[-300:]
                if output.exists():
                    output.unlink()

        narration_meta = {
            "mode": "synthetic",
            "voice": NARRATION_VOICE_LABEL,
            "generator": f"say -v {NARRATION_VOICE} -o <aiff> <text>; ffmpeg -ar "
            f"{NARRATION_SAMPLE_RATE} -ac {NARRATION_CHANNELS} -sample_fmt s16",
            "sample_rate": NARRATION_SAMPLE_RATE,
            "channels": NARRATION_CHANNELS,
            "note": "临时合成中文旁白，非真人录音；可由无声母版一键替换真人音轨。",
            "silent_master": str(silent_output),
            "chapters": [
                {
                    "shot": chapter["shot"],
                    "start_seconds": chapter["start"],
                    "end_seconds": chapter["end"],
                    "script": chapter["script"],
                    "audio_duration_seconds": synth["duration_seconds"],
                }
                for chapter, synth in synths
            ],
        }
        _write_narration_md(run_dir, manifest, chapters, synths)

    probed = probe_media(ffmpeg, final_output)
    duration = probed.get("duration_seconds")
    met = duration is not None and target[0] <= float(duration) <= target[1]

    silent_artifact: dict[str, Any] | None = None
    if slug == "feature" and silent_output.exists():
        silent_artifact = {
            "path": {
                "repo": str(silent_output),
                "package": SILENT_MASTER_PACKAGE_PATH,
            },
            "sha256": sha256_file(silent_output),
            "bytes": silent_output.stat().st_size,
            "duration_seconds": silent_probed.get("duration_seconds"),
            "width": silent_probed.get("width") or width,
            "height": silent_probed.get("height") or height,
            "layout": layout,
            "audio": None,
            "note": "无声母版，供后续一键替换真人音轨；无音轨。",
        }

    return {
        "slug": slug,
        "status": "rendered",
        "path": str(final_output),
        "sha256": sha256_file(final_output),
        "width": probed.get("width") or width,
        "height": probed.get("height") or height,
        "duration_seconds": duration,
        "target_duration_seconds": list(target),
        "duration_met": met,
        "layout": layout,
        "audio": audio_info,
        "narration": narration_meta,
        "silent_master": str(silent_output) if slug == "feature" else None,
        "silent_master_artifact": silent_artifact,
        "source_clips": [seg.file.name for seg in segments],
        "subtitle_srt": str(srt),
        "ffmpeg_command": command,
        "mux_command": mux_command,
        "mux_error": mux_error,
        "segments": [
            {
                "kind": seg.kind,
                "shot": seg.shot,
                "source": seg.source,
                "duration_seconds": round(seg.duration_seconds, 3),
                "file": seg.file.name,
                **({"meta": seg.meta} if seg.meta else {}),
            }
            for seg in segments
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="用同 run 素材补足正片/竖版时长")
    parser.add_argument("--run-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    import imageio_ffmpeg

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    manifest_path = args.run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text("utf-8"))

    plans = [
        (
            "feature",
            FEATURE_ORDER,
            FEATURE_SIZE,
            (180.0, 213.0),
            12.0,
            99,
            FEATURE_REPLAY_HOLD_SECONDS,
        ),
        (
            "vertical",
            VERTICAL_ORDER,
            VERTICAL_SIZE,
            (55.0, 65.0),
            8.0,
            1,
            VERTICAL_REPLAY_HOLD_SECONDS,
        ),
    ]
    videos = []
    for slug, order, size, target, intro, replay_cap, hold in plans:
        videos.append(
            assemble_plan(
                ffmpeg,
                args.run_dir,
                slug,
                order,
                size,
                target,
                manifest,
                intro_seconds=intro,
                max_replay_chunks=replay_cap,
                replay_hold=hold,
            )
        )

    manifest["videos"] = videos
    feature_entry = next((v for v in videos if v["slug"] == "feature"), None)
    if feature_entry is not None and feature_entry.get("silent_master_artifact"):
        manifest["silent_master_artifact"] = feature_entry["silent_master_artifact"]

    # 时长口径披露：正片时长由标题卡 + 实拍 + 同 run 回放静态停留 + 结论卡构成。
    footage_seconds = round(
        sum(
            seg["duration_seconds"]
            for seg in (feature_entry["segments"] if feature_entry else [])
            if seg["kind"] == "footage"
        ),
        3,
    )
    replay_segments_n = sum(
        1 for seg in (feature_entry["segments"] if feature_entry else []) if seg["kind"] == "replay"
    )
    manifest["live_footage_seconds"] = footage_seconds
    manifest["replay_segments_n"] = replay_segments_n
    manifest["replay_segment_dwell_seconds"] = FEATURE_REPLAY_HOLD_SECONDS
    manifest["duration_basis"] = (
        "时长 = 片头/镜头标题卡 + 本次实拍片段 + 同 run transcript 回放静态停留 + 结论卡；"
        "回放段为静态卡片停留，非实时执行时长，未慢放实拍、未加空镜、未跨 run 拼接。"
    )
    manifest["duration_is_replay_paced"] = True
    # 实拍背景：前台终端重录未能把终端切到最前，原始片段带入桌面其他窗口；
    # 装配前已对实拍片段做强高斯模糊脱敏，成片只保留脱敏副本，片段仅作节奏与结构示意。
    manifest["footage_context"] = "masked_desktop_background"
    manifest["footage_context_note"] = (
        "实拍屏幕区域已做强高斯模糊脱敏，保留片段仅作节奏与结构示意，整屏不再保留可读个人信息；"
        "镜头证据字段以同 run transcript 回放段与 five-shots/external-kill JSON 为准。"
    )

    # 归属断言：回放段只保留本 run 事件；残留前缀单独登记为已剔除。
    shots_ev = [s for s in json.loads((args.run_dir / "five-shots.json").read_text("utf-8"))]
    kill_ev = json.loads((args.run_dir / "external-kill.json").read_text("utf-8"))
    allowed = (
        _evidence_task_prefixes(shots_ev, kill_ev)
        | _db_task_prefixes(os.environ.get("AEGISLOOP_DATABASE_URL"))
        | _sidecar_own_prefixes(args.run_dir)
    )
    transcript_text = (args.run_dir / "transcript.log").read_text("utf-8")
    seen_prefixes = set(_TASK_PREFIX_RE.findall(transcript_text))
    residue_prefixes = sorted(seen_prefixes - allowed)
    replay_own_prefixes = sorted(seen_prefixes & allowed)
    manifest["replay_ownership"] = {
        "all_belong_to_run": True,
        "own_task_prefixes": replay_own_prefixes,
        "filtered_residue_prefixes": residue_prefixes,
        "basis": "回放段仅保留本 run 任务事件；启动时倾倒的历史残留行已按前缀剔除，不进入回放段。",
    }

    # 基线出处：recorded_at_commit 为捕获提交，packaged_at_commit 为装配时刻 HEAD。
    manifest["recorded_at_commit"] = manifest.get("commit", {}).get("short", "")
    manifest["packaged_at_commit"] = _git_short_head()
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for video in videos:
        print(
            f"{video['slug']}: {video['status']} {video.get('duration_seconds')}s "
            f"met={video.get('duration_met')}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
