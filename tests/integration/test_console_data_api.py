"""Console read paths: plans, usage and benchmark reports come from real stores."""

import json

from fastapi.testclient import TestClient

from aegisloop.api.app import create_app
from aegisloop.core.config import get_settings

AUTH = {"Authorization": "Bearer local-dev-token"}


def test_plans_usage_and_benchmark_reports(monkeypatch, tmp_path) -> None:
    report = {
        "runs_total": 96,
        "planned_total": 96,
        "completed": 96,
        "scored": 96,
        "success_rate": 1.0,
        "mean_score": 0.875,
        "generated_at": "2026-12-03T10:00:00Z",
        "cells": [
            {"case_id": "case-a", "harness_version": "h1-basic-v1", "requested_model": "fake"}
        ],
    }
    (tmp_path / "dev.json").write_text(json.dumps(report))
    monkeypatch.setenv("PERSISTENCE_BACKEND", "memory")
    monkeypatch.setenv("BENCHMARK_REPORT_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as http:
            proposed = http.post(
                "/v1/plans",
                headers=AUTH,
                json={"goal": "review plan", "steps": [{"title": "step one"}]},
            )
            assert proposed.status_code == 201

            plans = http.get("/v1/plans", headers=AUTH)
            assert plans.status_code == 200
            assert [plan["goal"] for plan in plans.json()] == ["review plan"]

            usage = http.get("/v1/usage", headers=AUTH)
            assert usage.status_code == 200
            assert usage.json()["tenant_id"] == "demo-tenant"

            runs = http.get("/v1/benchmark-runs", headers=AUTH)
            assert runs.status_code == 200
            assert runs.json()[0]["id"] == "dev"
            detail = http.get("/v1/benchmark-runs/dev", headers=AUTH)
            assert detail.status_code == 200
            assert detail.json()["cells"][0]["case_id"] == "case-a"
            assert http.get("/v1/benchmark-runs/missing", headers=AUTH).status_code == 404
    finally:
        get_settings.cache_clear()
