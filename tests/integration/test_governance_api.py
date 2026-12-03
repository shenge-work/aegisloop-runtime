"""Governance API: tenant registry, usage read, audit verification."""

from fastapi.testclient import TestClient

from aegisloop.api.app import create_app

HEADERS = {"Authorization": "Bearer local-dev-token"}


def client() -> TestClient:
    return TestClient(create_app())


def test_usage_defaults_to_the_current_month() -> None:
    with client() as http:
        response = http.get("/v1/usage", headers=HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["tenant_id"] == "demo-tenant"
    assert body["total_tokens"] == 0
    assert body["cost_micros"] == 0


def test_usage_rejects_a_foreign_tenant() -> None:
    with client() as http:
        response = http.get("/v1/usage?tenant_id=other", headers=HEADERS)
    assert response.status_code == 403


def test_tenant_lifecycle_is_audited_and_verifiable() -> None:
    with client() as http:
        created = http.post(
            "/v1/tenants",
            headers=HEADERS,
            json={"id": "acme", "name": "Acme", "plan": "team"},
        )
        assert created.status_code == 201
        assert created.json()["quota"]["max_concurrent_tasks"] == 8

        fetched = http.get("/v1/tenants/acme", headers=HEADERS)
        assert fetched.status_code == 200
        assert fetched.json()["plan"] == "team"

        audit = http.get("/v1/audit?tenant_id=demo-tenant", headers=HEADERS)
        assert audit.status_code == 200
        actions = [row["action"] for row in audit.json()]
        assert "tenant.create" in actions

        verified = http.get("/v1/audit/verify", headers=HEADERS)
        assert verified.status_code == 200
        body = verified.json()
        assert body["ok"] is True
        assert body["checked"] >= 1


def test_quota_update_is_audited() -> None:
    with client() as http:
        http.post(
            "/v1/tenants",
            headers=HEADERS,
            json={"id": "beta", "name": "Beta"},
        )
        updated = http.put(
            "/v1/tenants/beta/quota",
            headers=HEADERS,
            json={"quota": {"max_concurrent_tasks": 2, "max_tasks_per_day": 10}},
        )
        assert updated.status_code == 200
        assert updated.json()["quota"]["max_concurrent_tasks"] == 2

        rows = http.get("/v1/audit?tenant_id=demo-tenant", headers=HEADERS).json()
        assert any(row["action"] == "tenant.quota_update" for row in rows)


def test_duplicate_tenant_is_a_conflict() -> None:
    with client() as http:
        payload = {"id": "dup", "name": "Dup"}
        assert http.post("/v1/tenants", headers=HEADERS, json=payload).status_code == 201
        assert http.post("/v1/tenants", headers=HEADERS, json=payload).status_code == 409
