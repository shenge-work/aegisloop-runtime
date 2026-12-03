"""The memory API is read/forget only and always scoped to the caller."""

from httpx import ASGITransport, AsyncClient

from aegisloop.api.app import create_app
from aegisloop.core.config import get_settings
from aegisloop.security.provider import resolve_identity

AUTH = {"Authorization": "Bearer local-dev-token"}


async def test_list_and_forget_own_memory() -> None:
    app = create_app()
    identity = resolve_identity(get_settings(), "local-dev-token")
    record = await app.state.memory_service.remember_episodic(
        identity, task_id="api-seed", event_seq=1, content="偏好：先给结论"
    )

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/v1/memories")).status_code == 401
        listed = await client.get("/v1/memories", headers=AUTH)
        assert listed.status_code == 200
        assert [row["id"] for row in listed.json()] == [record.id]
        assert listed.json()[0]["content"] == "偏好：先给结论"

        deleted = await client.delete(f"/v1/memories/{record.id}", headers=AUTH)
        assert deleted.status_code == 204

        after = await client.get("/v1/memories", headers=AUTH)
        assert after.json() == []

        missing = await client.delete("/v1/memories/does-not-exist", headers=AUTH)
        assert missing.status_code == 404
