"""The create API answers 429 queue_saturated when the inflight gate is full."""

from fastapi.testclient import TestClient

from aegisloop.api.app import create_app
from aegisloop.core.config import get_settings

AUTH = {"Authorization": "Bearer local-dev-token"}


def test_create_returns_429_once_the_gate_is_full(monkeypatch) -> None:
    monkeypatch.setenv("PERSISTENCE_BACKEND", "memory")
    monkeypatch.setenv("WORKER_MAX_INFLIGHT", "1")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as http:
            first = http.post(
                "/v1/tasks",
                headers=AUTH,
                json={"goal": "first", "client_request_id": "bp-1"},
            )
            assert first.status_code == 201

            second = http.post(
                "/v1/tasks",
                headers=AUTH,
                json={"goal": "second", "client_request_id": "bp-2"},
            )
            assert second.status_code == 429
            assert "inflight" in second.json()["detail"]
    finally:
        get_settings.cache_clear()
