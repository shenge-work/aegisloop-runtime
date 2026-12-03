"""Benchmark report reads: only valid JSON, no path traversal."""

import json

from aegisloop.application.benchmark_reports import BenchmarkReportStore


def _write(root, name, **values):
    report = {"runs_total": 96, "completed": 96, "cells": [], **values}
    (root / name).write_text(json.dumps(report))


def test_lists_valid_reports_and_reads_detail(tmp_path) -> None:
    _write(tmp_path, "a.json", generated_at="2026-12-03T10:00:00Z", mean_score=0.9)
    _write(tmp_path, "b.json", generated_at="2026-12-04T10:00:00Z", mean_score=1.0)
    (tmp_path / "broken.json").write_text("{not json")
    (tmp_path / "notes.txt").write_text("{}")

    store = BenchmarkReportStore(tmp_path)
    rows = store.list_reports()
    assert [row["id"] for row in rows] == ["b", "a"]
    assert store.get_report("a")["mean_score"] == 0.9
    assert store.get_report("broken") is None
    assert store.get_report("../a") is None
    assert store.get_report("missing") is None


def test_missing_directory_is_empty(tmp_path) -> None:
    assert BenchmarkReportStore(tmp_path / "nope").list_reports() == []
