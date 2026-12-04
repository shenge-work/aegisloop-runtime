"""manifest 构建：把一次 run 的 commit、run 标识、哈希、时长、素材来源写成清单。

manifest 只记录本次真实运行采集到的字段；没有跑过的时长、分辨率、指标一律
留空或标记 ``skipped``，不预填模板数字。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1


def git_info(repo: Path) -> dict[str, Any]:
    """读取 commit 短码、全码与工作区是否脏；不执行任何写操作。"""

    def _git(*args: str) -> str:
        result = subprocess.run(
            ["git", *args], cwd=repo, capture_output=True, text=True, check=False
        )
        return result.stdout.strip()

    return {
        "short": _git("rev-parse", "--short", "HEAD"),
        "full": _git("rev-parse", "HEAD"),
        "dirty": bool(_git("status", "--porcelain")),
    }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _evidence_entry(path: Path) -> dict[str, Any]:
    entry: dict[str, Any] = {"path": str(path)}
    if path.exists():
        entry["sha256"] = sha256_file(path)
        entry["bytes"] = path.stat().st_size
    else:
        entry["sha256"] = None
    return entry


def _verification(shots: list[dict[str, Any]], kill_shot: dict[str, Any]) -> dict[str, Any]:
    by_shot = {shot["shot"]: shot for shot in shots}
    normal = by_shot.get("normal", {})
    recovery = by_shot.get("recovery", {})
    verification: dict[str, Any] = {
        "normal": {
            "event_seqs": normal.get("event_seqs"),
            "model_calls": normal.get("model_calls"),
            "tool_calls": normal.get("tool_calls"),
            "artifact_matches": normal.get("artifact_matches"),
        },
        "recovery": {
            "crashed_after_events": recovery.get("crashed_after_events"),
            "final_events": recovery.get("final_events"),
            "seqs_gap_free": recovery.get("seqs_gap_free"),
            "state_hash_matches_reference": recovery.get("state_hash_matches_reference"),
            "normalized_hash": recovery.get("normalized_hash"),
        },
        "external_kill": {
            "external_signal": kill_shot.get("external_signal"),
            "killed_returncode": kill_shot.get("killed_returncode"),
            "events_at_kill": kill_shot.get("events_at_kill"),
            "reaped_attempts": kill_shot.get("reaped_attempts"),
            "final_events": kill_shot.get("final_events"),
            "seqs_gap_free": kill_shot.get("seqs_gap_free"),
            "state_hash_matches_reference": kill_shot.get("state_hash_matches_reference"),
            "normalized_hash": kill_shot.get("normalized_hash"),
        },
    }
    hash_flags = [
        recovery.get("state_hash_matches_reference"),
        kill_shot.get("state_hash_matches_reference"),
    ]
    verification["all_hash_consistent"] = all(flag is True for flag in hash_flags)
    return verification


def build_manifest(
    *,
    repo: Path,
    run_id: str,
    mode: str,
    started_at: datetime,
    finished_at: datetime,
    shots: list[dict[str, Any]],
    kill_shot: dict[str, Any],
    watched: list[Any],
    transcript_path: Path,
    evidence_paths: list[Path],
    videos: list[dict[str, Any]],
    permission_reports: list[dict[str, Any]],
    commands: dict[str, str],
    footage_dir: Path | None,
) -> dict[str, Any]:
    per_task: dict[str, list[int]] = {}
    for event in watched:
        per_task.setdefault(event.task_id, []).append(event.event_seq)

    any_rendered = any(video.get("status") == "rendered" for video in videos)
    status = "rendered" if any_rendered else ("captured" if mode == "capture" else "dry-run")
    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "run_id": run_id,
        "commit": git_info(repo),
        "created_at": datetime.now(UTC).astimezone().isoformat(timespec="seconds"),
        "timing": {
            "started_at": started_at.isoformat(timespec="seconds"),
            "finished_at": finished_at.isoformat(timespec="seconds"),
            "elapsed_seconds": round((finished_at - started_at).total_seconds(), 3),
        },
        "mode": mode,
        "permissions": permission_reports,
        "verification": _verification(shots, kill_shot),
        "events": {
            "total_watched": len(watched),
            "per_task_seqs": per_task,
        },
        "evidence": [_evidence_entry(path) for path in evidence_paths],
        "transcript": _evidence_entry(transcript_path),
        "footage_dir": str(footage_dir) if footage_dir else None,
        "videos": videos,
        "commands": commands,
        "note": "事件与哈希均来自本次真实运行；未生成的视频字段保持空列表，不填占位值。",
    }


def write_manifest(run_dir: Path, manifest: dict[str, Any]) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "manifest.json"
    temporary = path.with_suffix(".json.tmp")
    body = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    temporary.write_text(body, encoding="utf-8")
    temporary.replace(path)
    return path


def new_run_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
