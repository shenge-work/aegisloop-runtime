"""实时事件表现层：直连 PostgreSQL ``task_events``，逐条打印新提交的事件。

数据源只有事件表本身：按 ``(task_id, event_seq)`` 增量轮询，并用
``aegisloop_events`` LISTEN/NOTIFY 通道提前唤醒。监听不到通知时退回轮询，
通知丢失也能靠游标从存储里补回——与 SSE 流同一套兜底思路。

本模块不构造、不缓存演示用事件，任何一行输出都对应数据库里的真实提交。
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import asyncpg
from asyncpg import InterfaceError, PostgresError

from aegisloop.infrastructure.streaming import CHANNEL

# 镜头需要展示的关键字段；其余 payload 内容不在终端逐条刷屏。
_KEY_PAYLOAD_FIELDS = (
    "worker_id",
    "tool",
    "step",
    "artifact_uri",
    "sha256",
    "model_calls",
    "tool_calls",
    "failure",
)

# 哈希类字段在终端行上截断展示，完整值进 manifest / 证据 JSON。
_HASH_PREFIX = 16


def _short_hash(value: str) -> str:
    return value if len(value) <= _HASH_PREFIX else f"{value[:_HASH_PREFIX]}…"


def summarize_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """挑出镜头要展示的关键字段；失败事件只留错误码。"""
    summary: dict[str, Any] = {}
    for key in _KEY_PAYLOAD_FIELDS:
        if key in payload and payload[key] is not None:
            summary[key] = payload[key]
    failure = summary.get("failure")
    if isinstance(failure, dict):
        summary["failure"] = failure.get("code") or str(failure)
    if isinstance(summary.get("sha256"), str):
        summary["sha256"] = _short_hash(summary["sha256"])
    return summary


def format_event_line(
    seq: int,
    event_type: str,
    task_id: str,
    payload: dict[str, Any],
) -> str:
    """把一条事件渲染成终端单行；字段顺序固定，便于后期对齐字幕。"""
    summary = summarize_payload(payload)
    parts = [f"task={task_id[:8]}"]
    parts.extend(f"{key}={value}" for key, value in summary.items())
    return f"[seq {seq:>2}] {event_type:<26} " + " ".join(parts)


@dataclass(slots=True)
class WatchedEvent:
    """一条被表现层观察到的真实事件，结构化留痕供 manifest 回溯。"""

    task_id: str
    event_seq: int
    event_type: str
    artifact_uri: str | None
    sha256: str | None
    payload: dict[str, Any]
    created_at: datetime
    wall_clock: float


class EventWatcher:
    """后台订阅 ``task_events``，每出现一条新事件就回调一次 sink。

    Args:
        url: SQLAlchemy/asyncpg DSN。
        sink: 收到格式化单行文本的回调；不传则只记录结构化事件。
        poll_interval: 轮询兜底间隔（秒），NOTIFY 唤醒会立即触发轮询。
    """

    def __init__(
        self,
        url: str,
        *,
        sink: Callable[[str], None] | None = None,
        poll_interval: float = 0.25,
    ) -> None:
        self._dsn = url.replace("postgresql+asyncpg://", "postgresql://", 1)
        self._sink = sink
        self._poll_interval = poll_interval
        self._seen: dict[str, int] = {}
        self.events: list[WatchedEvent] = []
        self._wake = asyncio.Event()
        self._connection: asyncpg.Connection | None = None

    def _on_notify(self, _connection: Any, _pid: int, _channel: str, _payload: str) -> None:
        # NOTIFY 只负责唤醒；事件内容一律回表读，不相信通知负载。
        self._wake.set()

    async def _connect(self) -> None:
        self._connection = await asyncpg.connect(self._dsn)
        await self._connection.add_listener(CHANNEL, self._on_notify)

    async def _poll_once(self) -> int:
        assert self._connection is not None
        rows = await self._connection.fetch(
            "SELECT task_id, event_seq, event_type, payload, created_at "
            "FROM task_events ORDER BY task_id, event_seq"
        )
        fresh = 0
        wall = time.monotonic()
        for row in rows:
            task_id = row["task_id"]
            seq = row["event_seq"]
            if seq <= self._seen.get(task_id, 0):
                continue
            self._seen[task_id] = seq
            raw_payload = row["payload"]
            if isinstance(raw_payload, str):
                payload = json.loads(raw_payload)
            else:
                payload = dict(raw_payload or {})
            event = WatchedEvent(
                task_id=task_id,
                event_seq=seq,
                event_type=row["event_type"],
                artifact_uri=payload.get("artifact_uri"),
                sha256=payload.get("sha256"),
                payload=payload,
                created_at=row["created_at"],
                wall_clock=wall,
            )
            self.events.append(event)
            if self._sink is not None:
                self._sink(format_event_line(seq, row["event_type"], task_id, payload))
            fresh += 1
        return fresh

    async def run(self, stop: asyncio.Event) -> None:
        """阻塞运行直到 ``stop`` 置位；连接断开时退避重连，不吞掉异常外的错误。"""
        backoff = 0.2
        while not stop.is_set():
            try:
                if self._connection is None or self._connection.is_closed():
                    await self._connect()
                    backoff = 0.2
                await self._poll_once()
            except (OSError, PostgresError, InterfaceError):
                if self._connection is not None and not self._connection.is_closed():
                    await self._connection.close()
                self._connection = None
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 2.0)
                continue
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self._poll_interval)
            except TimeoutError:
                pass
            self._wake.clear()
        if self._connection is not None and not self._connection.is_closed():
            await self._connection.close()

    def events_for(self, task_id: str) -> list[WatchedEvent]:
        return [event for event in self.events if event.task_id == task_id]

    @staticmethod
    def iso_now() -> str:
        return datetime.now(UTC).astimezone().isoformat(timespec="seconds")
