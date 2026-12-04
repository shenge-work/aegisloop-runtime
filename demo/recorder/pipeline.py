"""一键编排：五镜头正常跑通 + 外部 SIGKILL 后续写 + 哈希一致校验。

dry-run 与 capture 共用同一条执行路径：都是真实连本地 PostgreSQL、真实 worker
子进程；区别只在于 capture 模式为每个镜头启动一路真实屏幕录制。管道不伪造
事件，也不回放历史输出。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from demo.external_kill import run as run_external_kill
from demo.recorder.capture import TAIL_SECONDS, WARMUP_SECONDS, Recorder, ffmpeg_binary
from demo.recorder.events import EventWatcher, WatchedEvent
from demo.scenarios import (
    shot_approval_gate,
    shot_cross_tenant,
    shot_duplicate,
    shot_normal,
    shot_recovery,
)

SHOT_ORDER = [
    ("normal", shot_normal),
    ("recovery", shot_recovery),
    ("cross-tenant", shot_cross_tenant),
    ("duplicate-effect", shot_duplicate),
    ("approval-gate", shot_approval_gate),
]


@dataclass(slots=True)
class PipelineResult:
    run_id: str
    mode: str
    started_at: datetime
    finished_at: datetime
    elapsed_seconds: float
    shots: list[dict[str, Any]]
    kill_shot: dict[str, Any]
    watched: list[WatchedEvent]
    transcript_path: Path
    evidence_paths: list[Path]
    clips: list[dict[str, Any]] = field(default_factory=list)


class Transcript:
    """终端输出与落盘 transcript 双写，每行带本地时间戳。"""

    def __init__(self, path: Path, sink: Callable[[str], None] | None) -> None:
        self._path = path
        self._sink = sink
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = self._path.open("w", encoding="utf-8")

    def log(self, line: str) -> None:
        stamp = datetime.now(UTC).astimezone().strftime("%H:%M:%S.%f")[:-3]
        self._handle.write(f"[{stamp}] {line}\n")
        self._handle.flush()
        if self._sink is not None:
            self._sink(line)
        else:
            print(line)

    def close(self) -> None:
        self._handle.close()


def _verification_lines(result: PipelineResult) -> list[str]:
    lines: list[str] = []
    by_shot = {shot["shot"]: shot for shot in result.shots}
    normal = by_shot.get("normal", {})
    recovery = by_shot.get("recovery", {})
    kill = result.kill_shot
    lines.append("==== 校验结论（均来自本次真实运行输出）====")
    lines.append(
        f"[normal] 事件 {normal.get('event_seqs')} · "
        f"model_calls={normal.get('model_calls')} tool_calls={normal.get('tool_calls')} · "
        f"产物一致={normal.get('artifact_matches')}"
    )
    lines.append(
        f"[recovery] 第 {recovery.get('crashed_after_events')} 条后崩溃 → "
        f"续写到第 {recovery.get('final_events')} 条 · "
        f"序号无空洞={recovery.get('seqs_gap_free')} · "
        f"哈希一致={recovery.get('state_hash_matches_reference')} · "
        f"normalized_hash={recovery.get('normalized_hash')}"
    )
    lines.append(
        f"[external-kill] {kill.get('external_signal')} 返回码 {kill.get('killed_returncode')} · "
        f"事件停在第 {kill.get('events_at_kill')} 条 → 续写到第 {kill.get('final_events')} 条 · "
        f"reaped={kill.get('reaped_attempts')} · "
        f"序号无空洞={kill.get('seqs_gap_free')} · "
        f"哈希一致={kill.get('state_hash_matches_reference')} · "
        f"normalized_hash={kill.get('normalized_hash')}"
    )
    return lines


async def run_pipeline(
    url: str,
    *,
    run_id: str,
    run_dir: Path,
    mode: str,
    sink: Callable[[str], None] | None = None,
    screen_device: str = "1",
    mic_device: str | None = None,
) -> PipelineResult:
    artifacts = run_dir / "artifacts"
    footage_dir = run_dir / "footage"
    transcript_path = run_dir / "transcript.log"
    transcript = Transcript(transcript_path, sink)
    started_at = datetime.now(UTC).astimezone()
    ffmpeg = ffmpeg_binary() if mode == "capture" else None

    transcript.log(f"run_id={run_id} mode={mode} 数据库=本地嵌入式 PostgreSQL（无 Docker）")
    if mode == "capture" and ffmpeg is None:
        transcript.log("警告：未找到 ffmpeg（imageio-ffmpeg），只录 transcript，不录屏幕画面")

    watcher = EventWatcher(url, sink=transcript.log)
    stop_watch = asyncio.Event()
    watcher_task = asyncio.create_task(watcher.run(stop_watch))

    shots: list[dict[str, Any]] = []
    clips: list[dict[str, Any]] = []
    evidence_paths: list[Path] = []
    base = artifacts

    try:
        transcript.log("==== 阶段 1/2：五镜头正常跑通 ====")
        for name, coro in SHOT_ORDER:
            transcript.log(f"-- 镜头 {name} 开始 --")
            recorder: Recorder | None = None
            if mode == "capture" and ffmpeg is not None:
                recorder = Recorder(
                    footage_dir / f"{name}.mp4",
                    screen_device=screen_device,
                    mic_device=mic_device,
                )
                recorder.begin(ffmpeg)
                await asyncio.sleep(WARMUP_SECONDS)
            try:
                shot = await coro(url, base)
            finally:
                if recorder is not None:
                    await asyncio.sleep(TAIL_SECONDS)
                    recorder.stop()
                    command = recorder.command(ffmpeg)
                    sidecar = recorder.write_sidecar(shot=name, command=command, ffmpeg=ffmpeg)
                    clips.append(
                        {"shot": name, "clip": recorder.clip_path.name, "sidecar": str(sidecar)}
                    )
            shots.append(shot)
            transcript.log(f"-- 镜头 {name} 完成 --")

        transcript.log("==== 阶段 2/2：外部 SIGKILL → 租约过期 → reaper 续写 ====")
        recorder = None
        if mode == "capture" and ffmpeg is not None:
            recorder = Recorder(
                footage_dir / "external-kill.mp4",
                screen_device=screen_device,
                mic_device=mic_device,
            )
            recorder.begin(ffmpeg)
            await asyncio.sleep(WARMUP_SECONDS)
        try:
            kill_shot = await run_external_kill(url, base)
        finally:
            if recorder is not None:
                await asyncio.sleep(TAIL_SECONDS)
                recorder.stop()
                command = recorder.command(ffmpeg)
                sidecar = recorder.write_sidecar(
                    shot="external-kill", command=command, ffmpeg=ffmpeg
                )
                clips.append(
                    {
                        "shot": "external-kill",
                        "clip": recorder.clip_path.name,
                        "sidecar": str(sidecar),
                    }
                )
    finally:
        stop_watch.set()
        await watcher_task

    finished_at = datetime.now(UTC).astimezone()

    five_shots_path = run_dir / "five-shots.json"
    kill_path = run_dir / "external-kill.json"
    five_shots_path.write_text(
        json.dumps(shots, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    kill_path.write_text(
        json.dumps(kill_shot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    evidence_paths = [five_shots_path, kill_path]

    result = PipelineResult(
        run_id=run_id,
        mode=mode,
        started_at=started_at,
        finished_at=finished_at,
        elapsed_seconds=round((finished_at - started_at).total_seconds(), 3),
        shots=shots,
        kill_shot=kill_shot,
        watched=watcher.events,
        transcript_path=transcript_path,
        evidence_paths=evidence_paths,
        clips=clips,
    )
    try:
        for line in _verification_lines(result):
            transcript.log(line)
    finally:
        transcript.close()
    return result


def run_sync(url: str, *, run_id: str, run_dir: Path, mode: str, **kwargs: Any) -> PipelineResult:
    """同步入口，供 Makefile / CLI 调用。"""
    return asyncio.run(run_pipeline(url, run_id=run_id, run_dir=run_dir, mode=mode, **kwargs))


__all__ = ["PipelineResult", "run_pipeline", "run_sync", "SHOT_ORDER"]
