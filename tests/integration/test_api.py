from httpx import ASGITransport, AsyncClient

from aegisloop.api.app import create_app

AUTH = {"Authorization": "Bearer local-dev-token"}


async def test_health_and_task_api() -> None:
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/health/live")).status_code == 200
        assert (await client.post("/v1/tasks", json={})).status_code == 401

        payload = {"goal": "Build a report", "client_request_id": "api-request-1"}
        created = await client.post("/v1/tasks", json=payload, headers=AUTH)
        assert created.status_code == 201, created.text
        task = created.json()
        assert task["status"] == "PENDING"
        assert task["model_config"]["model"] == "deepseek-flash"

        repeated = await client.post("/v1/tasks", json=payload, headers=AUTH)
        assert repeated.json()["id"] == task["id"]

        events = await client.get(f"/v1/tasks/{task['id']}/events", headers=AUTH)
        assert events.status_code == 200
        assert [row["event_type"] for row in events.json()] == [
            "TASK_CREATED",
            "AUTHZ_DECISION",
        ]
        assert events.json()[0]["event_seq"] == 1

        canceled = await client.post(f"/v1/tasks/{task['id']}/cancel", headers=AUTH)
        assert canceled.status_code == 200
        assert canceled.json()["status"] == "CANCELED"


async def test_benchmark_execution_is_honestly_not_implemented() -> None:
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/v1/benchmark-runs", headers=AUTH)
        assert response.status_code == 501
        assert "not implemented" in response.json()["detail"]
