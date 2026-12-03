"""Trigger API: create, list and delete durable schedules."""

from fastapi.testclient import TestClient

from aegisloop.api.app import create_app

HEADERS = {"Authorization": "Bearer local-dev-token"}


def test_trigger_crud_round_trip() -> None:
    with TestClient(create_app()) as http:
        created = http.post(
            "/v1/triggers",
            headers=HEADERS,
            json={"goal": "summarise the inbox", "kind": "interval", "interval_seconds": 60},
        )
        assert created.status_code == 200
        trigger = created.json()
        assert trigger["kind"] == "interval"
        assert trigger["enabled"] is True

        listed = http.get("/v1/triggers", headers=HEADERS)
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()] == [trigger["id"]]

        deleted = http.delete(f"/v1/triggers/{trigger['id']}", headers=HEADERS)
        assert deleted.status_code == 204

        assert http.get("/v1/triggers", headers=HEADERS).json() == []


def test_trigger_interval_floor_is_enforced() -> None:
    with TestClient(create_app()) as http:
        response = http.post(
            "/v1/triggers",
            headers=HEADERS,
            json={"goal": "too hot", "interval_seconds": 1},
        )
    assert response.status_code == 422
