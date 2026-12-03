"""Role grant CRUD: owner writes, the same-process PDP sees it immediately."""

from fastapi.testclient import TestClient

from aegisloop.api.app import create_app
from aegisloop.api.dependencies import get_identity
from aegisloop.security.authz import Role
from aegisloop.security.identity import IdentityContext


def _identity(user_id: str, role: Role, scopes: set[str]) -> IdentityContext:
    return IdentityContext(
        subject=f"tenant-rbac/{user_id}",
        tenant_id="tenant-rbac",
        user_id=user_id,
        scopes=frozenset(scopes),
        session_id=None,
        policy_version="test",
        roles=frozenset({role.value}),
    )


def test_grant_list_revoke_and_whoami() -> None:
    app = create_app()
    state = {"identity": _identity("admin", Role.OWNER, {"audit:read"})}
    app.dependency_overrides[get_identity] = lambda: state["identity"]
    try:
        with TestClient(app) as http:
            created = http.post(
                "/v1/authz/grants",
                json={
                    "tenant_id": "tenant-rbac",
                    "subject": "tenant-rbac/user-b",
                    "role": "operator",
                },
            )
            assert created.status_code == 201, created.text
            assert created.json()["role"] == "operator"

            listed = http.get("/v1/authz/grants/tenant-rbac")
            assert listed.status_code == 200, listed.text
            assert [row["subject"] for row in listed.json()["grants"]] == ["tenant-rbac/user-b"]

            state["identity"] = _identity("user-b", Role.VIEWER, set())
            me = http.get("/v1/authz/me")
            assert me.status_code == 200
            assert me.json()["effective_roles"] == ["operator", "viewer"]
            assert "task:create" in me.json()["actions"]

            state["identity"] = _identity("admin", Role.OWNER, {"audit:read"})
            deleted = http.delete(
                "/v1/authz/grants/tenant-rbac/operator", params={"subject": "tenant-rbac/user-b"}
            )
            assert deleted.status_code == 204, deleted.text

            state["identity"] = _identity("user-b", Role.VIEWER, set())
            assert http.get("/v1/authz/me").json()["effective_roles"] == ["viewer"]
    finally:
        app.dependency_overrides.clear()


def test_viewer_cannot_grant() -> None:
    app = create_app()
    app.dependency_overrides[get_identity] = lambda: _identity(
        "viewer", Role.VIEWER, {"audit:read"}
    )
    try:
        with TestClient(app) as http:
            response = http.post(
                "/v1/authz/grants",
                json={"tenant_id": "tenant-rbac", "subject": "u", "role": "viewer"},
            )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 403
    assert response.json()["detail"] == "AUTHZ_DENIED"
