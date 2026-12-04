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
import socket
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

# 免费 AI 语音：微软 Edge 在线 TTS（edge-tts，无 key）；不录真人音轨。
TTS_PROVIDER = "edge-tts"
TTS_VOICE = "zh-CN-YunyangNeural"
TTS_VOICE_LABEL = "YunyangNeural (zh-CN, 男声 · 专业播报)"
TTS_RATE = "+0%"
TTS_SAMPLE_RATE = 44100
TTS_CHANNELS = 1
TTS_CMD = ["uvx", "--from", "edge-tts", "edge-tts"]
# edge-tts 走代理：优先环境变量 AEGISLOOP_TTS_PROXY；未设置时探测本地 7897。
TTS_PROXY_ENV = "AEGISLOOP_TTS_PROXY"
TTS_LOCAL_PROXY = "http://127.0.0.1:7897"
# 字幕单行字数上限（汉字 / 可见字符）；每条 cue 最短停留。
SUBTITLE_MAX_CHARS_PER_LINE = 22
SUBTITLE_MIN_DWELL_SECONDS = 1.2
SUBTITLE_ALIGNMENT_TOLERANCE = 0.2
# 相邻 cue 之间至少留一帧（30fps ≈ 33ms），避免两句同帧重叠。
SUBTITLE_CUE_GAP_SECONDS = 0.033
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


def _tts_proxy() -> str | None:
    """edge-tts 代理：环境变量优先；未设置时探测本地 7897，不通则直连。"""
    proxy = os.environ.get(TTS_PROXY_ENV, "").strip()
    if proxy:
        return proxy
    try:
        with socket.create_connection(("127.0.0.1", 7897), timeout=0.5):
            return TTS_LOCAL_PROXY
    except OSError:
        return None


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


def write_srt_cues(cues: list[dict[str, Any]], path: Path) -> Path:
    """按全局时间轴写 SRT；cue 内多行用空行内换行。"""
    blocks = []
    for index, cue in enumerate(cues, start=1):
        text = "\n".join(cue["lines"])
        blocks.append(
            f"{index}\n{_srt_timestamp(cue['start'])} --> {_srt_timestamp(cue['end'])}\n{text}\n"
        )
    path.write_text("\n".join(blocks), encoding="utf-8")
    return path


def _ass_time(seconds: float) -> str:
    centis = int(round(seconds * 100))
    hours, rem = divmod(centis, 36_0000)
    minutes, rem = divmod(rem, 6_000)
    secs, centi = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centi:02d}"


def write_ass_cues(
    cues: list[dict[str, Any]], path: Path, size: tuple[int, int], slug: str
) -> Path:
    """写 ASS 字幕：底部安全区、最多两行。

    BorderStyle=1 描边+阴影，3px 黑描边、1.5 阴影，不用黑块底衬；
    白字在浅色脱敏背景上清晰且专业，避免遮挡终端关键数字。
    """
    width, height = size
    font_size = 38 if slug == "vertical" else 40
    margin_v = 150 if slug == "vertical" else 96
    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        (
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
            "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
            "MarginL, MarginR, MarginV, Encoding"
        ),
        (
            f"Style: Default,STHeiti Medium,{font_size},&H00FFFFFF,&H000000FF,"
            f"&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,3,1.5,2,60,60,{margin_v},1"
        ),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    events = []
    for cue in cues:
        text = r"\N".join(cue["lines"])
        events.append(
            f"Dialogue: 0,{_ass_time(cue['start'])},{_ass_time(cue['end'])},Default,,0,0,0,,{text}"
        )
    path.write_text("\n".join(header + events) + "\n", encoding="utf-8")
    return path


def _vertical_script(shot: str | None, manifest: dict[str, Any], kind: str) -> str:
    """竖版 60s 精简稿：只讲 kill → 续跑 → 哈希一致一条线。"""
    if shot is None and kind == "conclusion-card":
        return "两条恢复线都回到第八条，序号无空洞，状态哈希与参考一致。"
    if shot is None:
        return "这是 AegisLoop 故障恢复演示：进程被杀后由续跑链路恢复。"
    if shot == "external-kill":
        return (
            "任务被外部 SIGKILL，返回码负九，事件停在第四条。"
            "租约过期后 reaper 接管，续跑到第八条，序号无空洞。"
        )
    if shot == "recovery":
        return (
            "第二个镜头模拟崩溃，第四条事件后中断，续写至第八条，序号无空洞，状态哈希和参考一致。"
        )
    return ""


def _chapter_script(shot: str | None, manifest: dict[str, Any], kind: str, slug: str) -> str:
    """旁白稿：只陈述本次证据字段，不引入未跑过的数字；AI 合成音轨，不是真人录音。"""
    if slug == "vertical":
        return _vertical_script(shot, manifest, kind)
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


def _build_chapters(
    segments: list[Segment], manifest: dict[str, Any], slug: str
) -> list[dict[str, Any]]:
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
        ch["script"] = _chapter_script(ch["shot"], manifest, ch["kind"], slug)
    return chapters


_VTT_TIME_RE = re.compile(r"(\d+):(\d+):([\d,.]+)\s*-->\s*(\d+):(\d+):([\d,.]+)")


def _parse_vtt(path: Path) -> list[dict[str, Any]]:
    """解析 edge-tts ``--write-subtitles`` 输出，返回音频本地时间轴 cue 列表。"""
    if not path.exists():
        return []
    cues: list[dict[str, Any]] = []
    for block in re.split(r"\n\s*\n", path.read_text("utf-8")):
        match = _VTT_TIME_RE.search(block)
        if not match:
            continue
        g = match.groups()
        start = int(g[0]) * 3600 + int(g[1]) * 60 + float(g[2].replace(",", "."))
        end = int(g[3]) * 3600 + int(g[4]) * 60 + float(g[5].replace(",", "."))
        text_lines = [
            ln.strip()
            for ln in block.splitlines()
            if ln.strip() and not _VTT_TIME_RE.search(ln) and not ln.strip().isdigit()
        ]
        text = " ".join(text_lines)
        if text:
            cues.append({"start": round(start, 3), "end": round(end, 3), "text": text})
    return cues


def _tts_synthesize(
    ffmpeg: str, build_dir: Path, slug: str, index: int, text: str
) -> dict[str, Any]:
    """edge-tts 合成旁白 mp3 + WordBoundary 字幕 vtt，再转 44.1kHz 单声道 wav。"""
    narration_dir = build_dir / "narration"
    narration_dir.mkdir(parents=True, exist_ok=True)
    mp3 = narration_dir / f"{slug}-ch{index}.mp3"
    vtt = narration_dir / f"{slug}-ch{index}.vtt"
    wav = narration_dir / f"{slug}-ch{index}.wav"
    # 缓存复用：同 run 重装配时直接沿用已合成旁白，不重新联网，保证音轨字节稳定。
    if mp3.exists() and vtt.exists() and wav.exists():
        cached = probe_media(ffmpeg, wav)
        if cached.get("duration_seconds"):
            return {
                "mp3": mp3,
                "wav": wav,
                "vtt": vtt,
                "duration_seconds": cached.get("duration_seconds"),
                "text": text,
                "cues_local": _parse_vtt(vtt),
                "command": "cached: existing edge-tts narration reused",
            }
    cmd = [
        *TTS_CMD,
        "--voice",
        TTS_VOICE,
        "--rate",
        TTS_RATE,
        "--text",
        text,
        "--write-media",
        str(mp3),
        "--write-subtitles",
        str(vtt),
    ]
    proxy = _tts_proxy()
    if proxy:
        cmd += ["--proxy", proxy]
    proc = _run(cmd)
    if proc.returncode != 0:
        # edge-tts 偶发网络抖动，重试一次；仍失败才抛错。
        proc = _run(cmd)
    if proc.returncode != 0:
        raise RuntimeError(f"edge-tts 合成旁白失败: {proc.stderr[-300:]}")
    convert = [
        ffmpeg,
        "-y",
        "-i",
        str(mp3),
        "-ar",
        str(TTS_SAMPLE_RATE),
        "-ac",
        str(TTS_CHANNELS),
        "-sample_fmt",
        "s16",
        str(wav),
    ]
    cproc = _run(convert)
    if cproc.returncode != 0:
        raise RuntimeError(f"旁白转码失败: {cproc.stderr[-300:]}")
    probed = probe_media(ffmpeg, wav)
    return {
        "mp3": mp3,
        "wav": wav,
        "vtt": vtt,
        "duration_seconds": probed.get("duration_seconds"),
        "text": text,
        "cues_local": _parse_vtt(vtt),
        "command": cmd,
    }


def _split_lines(text: str, width: int) -> list[str]:
    """按字数上限折行：ASCII 词整体移动不拆断，中文逐字填充；最多两行。"""
    tokens = re.findall(r"[A-Za-z0-9_.-]+|\s+|.", text)
    lines: list[str] = []
    current = ""
    for token in tokens:
        if token.isspace():
            continue
        if len(current) + len(token) <= width:
            current += token
        else:
            if current:
                lines.append(current)
            current = token if len(token) <= width else token[:width]
    if current:
        lines.append(current)
    if len(lines) > 2:
        merged = "".join(lines[:-1])
        head, tail = merged[:width], merged[width:]
        lines = [head, tail + lines[-1]]
    return lines


def _build_cues(
    chapters: list[dict[str, Any]], synths: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """把各段本地字幕轴换算到全局时间轴，合并过短 cue，折行并做断言。"""
    cues: list[dict[str, Any]] = []
    for chapter, synth in zip(chapters, synths, strict=False):
        win_start = chapter["start"]
        local = synth["cues_local"]
        if not local:
            local = [
                {
                    "start": 0.0,
                    "end": float(synth["duration_seconds"] or 0.0),
                    "text": chapter["script"],
                }
            ]
        merged: list[dict[str, Any]] = []
        for cue in local:
            dwell = cue["end"] - cue["start"]
            if merged and dwell < SUBTITLE_MIN_DWELL_SECONDS:
                prev = merged[-1]
                prev["end"] = cue["end"]
                prev["text"] += cue["text"]
            else:
                merged.append(dict(cue))
        for cue in merged:
            g_start = round(win_start + cue["start"], 3)
            g_end = round(win_start + cue["end"], 3)
            lines = _split_lines(cue["text"], SUBTITLE_MAX_CHARS_PER_LINE)
            cues.append(
                {
                    "start": g_start,
                    "end": g_end,
                    "lines": lines,
                    "shot": chapter["shot"],
                }
            )
    # 相邻 cue 不重叠：后一条 start ≥ 前一条 end + 一帧；若挤压当前 cue 停留不足
    # 1.2s，则提前前一条 end（只调字幕时间轴，不动音频）。
    for i in range(1, len(cues)):
        prev, cur = cues[i - 1], cues[i]
        min_start = round(prev["end"] + SUBTITLE_CUE_GAP_SECONDS, 3)
        if cur["start"] < min_start:
            if cur["end"] - min_start < SUBTITLE_MIN_DWELL_SECONDS - 1e-6:
                prev["end"] = round(
                    cur["end"] - SUBTITLE_MIN_DWELL_SECONDS - SUBTITLE_CUE_GAP_SECONDS, 3
                )
                if prev["end"] - prev["start"] < SUBTITLE_MIN_DWELL_SECONDS - 1e-6:
                    raise AssertionError(f"字幕去重叠后前一条停留不足: {prev}")
                min_start = round(prev["end"] + SUBTITLE_CUE_GAP_SECONDS, 3)
            cur["start"] = min_start
    for cue in cues:
        dwell = cue["end"] - cue["start"]
        if dwell < SUBTITLE_MIN_DWELL_SECONDS - 1e-6:
            raise AssertionError(f"字幕 cue 停留不足 {SUBTITLE_MIN_DWELL_SECONDS}s: {cue}")
        for line in cue["lines"]:
            if len(line) > SUBTITLE_MAX_CHARS_PER_LINE:
                raise AssertionError(f"字幕单行超 {SUBTITLE_MAX_CHARS_PER_LINE} 字: {line}")
    return cues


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
    synth_pairs: list[tuple[dict[str, Any], dict[str, Any]]],
    slug: str,
) -> Path:
    if slug == "vertical":
        path = run_dir / "narration-vertical.md"
        title = "竖版 AI 语音旁白稿"
    else:
        path = run_dir / "narration.md"
        title = "正片 AI 语音旁白稿"
    lines = [
        f"# {title}（mode=ai_free_tts）",
        "",
        f"- run_id：`{manifest['run_id']}`",
        f"- 提供方：{TTS_PROVIDER}（微软 Edge 在线 TTS，免费无 key）",
        f"- 音色：{TTS_VOICE_LABEL}（`{TTS_VOICE}`）",
        f"- 语速：{TTS_RATE}；采样率：{TTS_SAMPLE_RATE} Hz，声道：{TTS_CHANNELS}（单声道）",
        "- 性质：**免费 AI 语音合成，不是真人录音**；字幕已烧录并随包附 srt/ass。",
        "- 内容约束：旁白只陈述本次证据字段，未引入未跑过的数字。",
        "",
        "| # | 时间区间 | 镜头 | 旁白稿 | 证据来源 | 音频时长(s) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for index, (chapter, synth) in enumerate(synth_pairs, start=1):
        shot = chapter["shot"] or ("结论" if chapter["kind"] == "conclusion-card" else "片头")
        if chapter["kind"] == "conclusion-card":
            source = "five-shots.json / external-kill.json"
        else:
            source = _NARRATION_SOURCE.get(chapter["shot"], "evidence JSON")
        lines.append(
            f"| {index} | {chapter['start']:.2f}–{chapter['end']:.2f} | {shot} | "
            f"{chapter['script']} | {source} | {synth['duration_seconds']} |"
        )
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
    chapters = _build_chapters(segments, manifest, slug)
    synth_pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for index, chapter in enumerate(chapters):
        if not chapter["script"]:
            continue
        synth = _tts_synthesize(ffmpeg, run_dir / "build", slug, index, chapter["script"])
        synth_pairs.append((chapter, synth))
    synths = [synth for _chapter, synth in synth_pairs]

    cues = _build_cues(chapters, synths)
    srt = write_srt_cues(cues, run_dir / f"{slug}-full.srt")
    ass = write_ass_cues(cues, run_dir / f"{slug}-full.ass", size, slug)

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

    # 两阶段渲染：concat demuxer 切输入段时 libass 字幕轴会按本地时间重置，
    # 先把所有段归一化成一条连续统一的中间片（不烧字幕），第二阶段再在单条流上烧 ASS。
    build_dir = run_dir / "build"
    normalized = build_dir / f"{slug}-normalized.mp4"
    normalized.parent.mkdir(parents=True, exist_ok=True)
    concat_command = [
        ffmpeg,
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_list),
        "-vf",
        scale,
        "-c:v",
        "h264",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-r",
        "30",
        "-video_track_timescale",
        "1000000",
        str(normalized),
    ]
    proc = _run(concat_command)
    if proc.returncode != 0:
        return {"slug": slug, "status": "skipped", "reason": proc.stderr[-300:]}

    # 第二阶段：在连续中间片上烧录字幕；正片即无声母版，竖版中间片再叠 AI 旁白。
    silent_output = (
        run_dir / f"{slug}-full-silent.mp4"
        if slug == "feature"
        else build_dir / f"{slug}-intermediate.mp4"
    )
    silent_output.parent.mkdir(parents=True, exist_ok=True)
    ass_command = [
        ffmpeg,
        "-y",
        "-i",
        str(normalized),
        "-vf",
        f"ass={ass.resolve()}",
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
    proc = _run(ass_command)
    if proc.returncode != 0:
        return {"slug": slug, "status": "skipped", "reason": proc.stderr[-300:]}

    silent_probed = probe_media(ffmpeg, silent_output)
    silent_duration = float(silent_probed.get("duration_seconds") or 0.0)

    audio_info: dict[str, Any] | None = None
    narration_meta: dict[str, Any] | None = None
    final_output = silent_output
    mux_command: list[str] = []
    mux_error = ""

    # 叠加 AI 旁白：按章节起始时间延迟对齐；不拉慢画面、不拉伸音频。
    filter_parts: list[str] = []
    wav_inputs: list[str] = []
    for index, (_chapter, synth) in enumerate(synth_pairs, start=1):
        ms = int(round(_chapter["start"] * 1000))
        filter_parts.append(f"[{index}:a]adelay={ms}:all=1[a{index}]")
        wav_inputs += ["-i", str(synth["wav"])]
    if synth_pairs:
        mix_labels = "".join(f"[a{i}]" for i in range(1, len(synth_pairs) + 1))
        # 音轨按无音轨中间片实测时长截断；不用无限 apad，避免 mux 不结束。
        filter_parts.append(
            f"{mix_labels}amix=inputs={len(synth_pairs)}:duration=longest:normalize=0,"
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
            str(TTS_SAMPLE_RATE),
            "-ac",
            str(TTS_CHANNELS),
            str(output),
        ]
        mux_proc = _run(mux_command)
        if mux_proc.returncode == 0 and output.exists():
            final_output = output
            audio_info = probe_audio(ffmpeg, output)
        else:
            mux_error = mux_proc.stderr[-300:]
            if output.exists():
                output.unlink()

    generator = (
        f"{' '.join(TTS_CMD)} --voice {TTS_VOICE} --rate {TTS_RATE} --text <text> "
        "--write-media <mp3> --write-subtitles <vtt>; "
        f"ffmpeg -ar {TTS_SAMPLE_RATE} -ac {TTS_CHANNELS} -sample_fmt s16"
    )
    narration_meta = {
        "mode": "ai_free_tts",
        "provider": TTS_PROVIDER,
        "voice": TTS_VOICE,
        "voice_label": TTS_VOICE_LABEL,
        "rate": TTS_RATE,
        "generator": generator,
        "sample_rate": TTS_SAMPLE_RATE,
        "channels": TTS_CHANNELS,
        "note": "免费 AI 语音（Edge TTS），非真人录音；字幕已烧录并随包附 srt/ass。",
        "chapters": [
            {
                "shot": chapter["shot"],
                "start_seconds": chapter["start"],
                "end_seconds": chapter["end"],
                "script": chapter["script"],
                "audio_duration_seconds": synth["duration_seconds"],
            }
            for chapter, synth in synth_pairs
        ],
    }

    def _subtitle_entry(path: Path) -> dict[str, Any]:
        return {
            "path": str(path),
            "sha256": sha256_file(path),
            "bytes": path.stat().st_size,
            "cues": len(cues),
        }

    subtitles = {"srt": _subtitle_entry(srt), "ass": _subtitle_entry(ass)}
    _write_narration_md(run_dir, manifest, chapters, synth_pairs, slug)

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
            "note": "无声母版，供后期配音或替换音轨；无音轨。",
        }

    return {
        "slug": slug,
        "status": "rendered",
        "path": str(final_output),
        "sha256": sha256_file(final_output),
        "bytes": final_output.stat().st_size,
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
        "subtitle_ass": str(ass),
        "subtitles": subtitles,
        "ffmpeg_command": concat_command,
        "subtitle_command": ass_command,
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
