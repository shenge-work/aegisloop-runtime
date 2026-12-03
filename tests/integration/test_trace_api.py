"""Trace API: one trace id reconstructs the committed causal chain."""

from fastapi.testclient import TestClient

from aegisloop.api.app import create_app

HEADERS = {"Authorization": "Bearer local-dev-token"}


def test_task_trace_returns_trace_id_and_ordered_events() -> None:
    with TestClient(create_app()) as http:
        created = http.post(
            "/v1/tasks",
            headers=HEADERS,
            json={
                "goal": "trace me",
                "client_request_id": "trace-api-1",
                "model_config": {"provider": "fake"},
                "budget": {"max_tokens": 1000, "max_tool_calls": 2},
            },
        )
        assert created.status_code == 201
        task_id = created.json()["id"]

        response = http.get(f"/v1/tasks/{task_id}/trace", headers=HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["trace_id"]
    assert body["task_id"] == task_id
    assert body["events"][0]["event_type"] == "TASK_CREATED"
    assert body["events"][0]["payload"]["trace_id"] == body["trace_id"]
    assert body["finished_at"] is None
    assert body["duration_ms"] == 0
