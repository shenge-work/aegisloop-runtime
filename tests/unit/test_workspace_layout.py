"""Workspace zones: four semantic roots, read-only inputs, writable outputs."""

from pathlib import Path

from aegisloop.infrastructure.tools.files import (
    WORKSPACE_ZONES,
    FileTools,
    ensure_project_layout,
)


def test_layout_creates_four_zones_without_deleting_existing(tmp_path: Path) -> None:
    (tmp_path / "uploads").mkdir()
    (tmp_path / "uploads" / "keep.txt").write_text("keep", encoding="utf-8")
    ensure_project_layout(tmp_path)
    assert {path.name for path in tmp_path.iterdir()} >= set(WORKSPACE_ZONES)
    assert (tmp_path / "uploads" / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_writes_are_limited_to_deliver_and_tmp(tmp_path: Path) -> None:
    tools = FileTools(tmp_path, workspace_layout=True)
    assert tools.write("notes/a.txt", "nope") == {"error": "zone_required"}
    assert tools.write("uploads/a.txt", "nope") == {"error": "read_only_zone"}
    assert tools.write("repos/a.txt", "nope") == {"error": "read_only_zone"}

    written = tools.write("deliver/a.txt", "ok")
    assert written["path"] == "deliver/a.txt"
    assert tools.write("tmp/draft.txt", "draft")["created"] is True
    assert tools.read("deliver/a.txt")["content"] == "ok"


def test_search_defaults_to_uploads_and_is_zone_scoped(tmp_path: Path) -> None:
    tools = FileTools(tmp_path, workspace_layout=True)
    tools.write(
        "deliver/report.txt",
        "needle",
    )
    (tmp_path / "uploads").mkdir(exist_ok=True)
    (tmp_path / "uploads" / "input.txt").write_text("needle", encoding="utf-8")

    default = tools.search("needle")
    assert default["matches"] == ["uploads/input.txt:1:needle"]

    scoped = tools.search("needle", "deliver")
    assert scoped["matches"] == ["deliver/report.txt:1:needle"]


def test_patch_cannot_write_back_into_uploads(tmp_path: Path) -> None:
    tools = FileTools(tmp_path, workspace_layout=True)
    (tmp_path / "uploads" / "input.txt").write_text("old", encoding="utf-8")
    result = tools.patch("uploads/input.txt", "old", "new")
    assert result == {"error": "read_only_zone"}
