"""真实终端会话录制封装。

``Recorder`` 启动一路 ffmpeg avfoundation 录制，只录本次 run 的真实终端会话；
dry-run 模式不实例化本类。素材落盘到 run 目录的 ``footage/``，每个片段配一份
sidecar JSON 记录命令、起止时间与哈希，供 manifest 回溯。
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from demo.recorder.manifest import sha256_file

# avfoundation 设备初始化需要约 1 秒才出帧；预热期过后再开跑镜头，
# 镜头结束后保留一小段尾帧，避免快镜头片段被首尾切掉。
WARMUP_SECONDS = 1.0
TAIL_SECONDS = 0.8

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_SIZE_RE = re.compile(r"Video:.*?(\d{3,5})x(\d{3,5})")


def ffmpeg_binary() -> str | None:
    """返回可用的 ffmpeg 路径；imageio-ffmpeg 未安装时返回 None。"""
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        return None


def probe_media(ffmpeg: str, path: Path) -> dict[str, object]:
    """用 ffmpeg -i 解析片段真实时长与分辨率；静态构建没有 ffprobe。"""
    if not path.exists():
        return {}
    proc = subprocess.run(
        [ffmpeg, "-i", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    info: dict[str, object] = {}
    duration = _DURATION_RE.search(proc.stderr)
    if duration:
        hours, minutes, seconds = duration.groups()
        info["duration_seconds"] = round(int(hours) * 3600 + int(minutes) * 60 + float(seconds), 3)
    size = _SIZE_RE.search(proc.stderr)
    if size:
        info["width"] = int(size.group(1))
        info["height"] = int(size.group(2))
    return info


def list_avfoundation_devices(ffmpeg: str) -> str:
    """列出 avfoundation 采集设备（屏幕/麦克风），输出供人工核对索引。"""
    proc = subprocess.run(
        [ffmpeg, "-f", "avfoundation", "-list_devices", "true", "-i", ""],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stderr


@dataclass(slots=True)
class Recorder:
    clip_path: Path
    screen_device: str
    mic_device: str | None = None
    fps: int = 30
    _proc: subprocess.Popen[bytes] | None = None
    _started_at: datetime | None = None

    def command(self, ffmpeg: str) -> list[str]:
        audio = self.mic_device if self.mic_device else "none"
        command = [
            ffmpeg,
            "-y",
            "-f",
            "avfoundation",
            "-framerate",
            str(self.fps),
            "-capture_cursor",
            "1",
            "-i",
            f"{self.screen_device}:{audio}",
        ]
        if self.mic_device is None:
            command.append("-an")
        command += ["-c:v", "h264", "-pix_fmt", "yuv420p", str(self.clip_path)]
        return command

    def begin(self, ffmpeg: str) -> None:
        self.clip_path.parent.mkdir(parents=True, exist_ok=True)
        self._started_at = datetime.now(UTC).astimezone()
        self._proc = subprocess.Popen(
            self.command(ffmpeg),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

    def stop(self) -> int:
        if self._proc is None:
            return -1
        assert self._proc.stdin is not None
        self._proc.stdin.write(b"q")
        self._proc.stdin.flush()
        try:
            return self._proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            return self._proc.wait(timeout=10)

    def write_sidecar(self, *, shot: str, command: list[str], ffmpeg: str) -> Path:
        finished_at = datetime.now(UTC).astimezone()
        started = self._started_at
        elapsed = round((finished_at - started).total_seconds(), 3) if started else None
        sidecar = self.clip_path.with_suffix(".clip.json")
        record: dict[str, object] = {
            "shot": shot,
            "clip": self.clip_path.name,
            "started_at": started.isoformat(timespec="seconds") if started else None,
            "finished_at": finished_at.isoformat(timespec="seconds"),
            "elapsed_seconds": elapsed,
            "fps": self.fps,
            "command": command,
        }
        if self.clip_path.exists():
            record["sha256"] = sha256_file(self.clip_path)
            record["bytes"] = self.clip_path.stat().st_size
            record.update(probe_media(ffmpeg, self.clip_path))
        body = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
        sidecar.write_text(body, encoding="utf-8")
        return sidecar
