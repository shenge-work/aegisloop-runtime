"""API layer negative cases: production refuses the local token and anonymous calls."""

import pytest
from fastapi.testclient import TestClient

from aegisloop.api.app import create_app
from aegisloop.core.config import get_settings

PAYLOAD = {"goal": "probe", "client_request_id": "req-1"}


@pytest.fixture
def production_client(monkeypatch) -> TestClient:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET", "test-secret")
    monkeypatch.setenv("JWT_TENANT_MAP", "claim-a:tenant-a")
    get_settings.cache_clear()
    try:
        yield TestClient(create_app())
    finally:
        get_settings.cache_clear()


def test_anonymous_request_is_401(production_client: TestClient) -> None:
    assert production_client.post("/v1/tasks", json=PAYLOAD).status_code == 401


def test_local_token_is_401_in_production(production_client: TestClient) -> None:
    response = production_client.post(
        "/v1/tasks", json=PAYLOAD, headers={"Authorization": "Bearer local-dev-token"}
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Valid credentials required"}


def test_local_mode_accepts_the_local_token(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "local")
    get_settings.cache_clear()
    try:
        client = TestClient(create_app())
        response = client.post(
            "/v1/tasks",
            json=PAYLOAD,
            headers={"Authorization": "Bearer local-dev-token"},
        )
        assert response.status_code == 201
    finally:
        get_settings.cache_clear()
