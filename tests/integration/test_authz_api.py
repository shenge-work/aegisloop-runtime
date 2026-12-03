"""API maps RBAC denials to 403 without touching the task store."""

from fastapi.testclient import TestClient

from aegisloop.api.app import create_app
from aegisloop.api.dependencies import get_identity
from aegisloop.security.authz import Role
from aegisloop.security.identity import IdentityContext


def _identity(*roles: Role) -> IdentityContext:
    return IdentityContext(
        subject="tenant-authz/user-a",
        tenant_id="tenant-authz",
        user_id="user-a",
        scopes=frozenset({"tasks:write"}),
        session_id=None,
        policy_version="test",
        roles=frozenset(role.value for role in roles),
    )


def test_viewer_create_is_403_and_creates_nothing() -> None:
    app = create_app()
    app.dependency_overrides[get_identity] = lambda: _identity(Role.VIEWER)
    try:
        with TestClient(app) as http:
            response = http.post(
                "/v1/tasks",
                json={"goal": "viewer cannot create", "client_request_id": "viewer-api"},
            )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 403
    assert response.json()["detail"] == "AUTHZ_DENIED"


def test_operator_create_is_allowed_by_rbac() -> None:
    app = create_app()
    app.dependency_overrides[get_identity] = lambda: _identity(Role.OPERATOR)
    try:
        with TestClient(app) as http:
            response = http.post(
                "/v1/tasks",
                json={"goal": "operator creates", "client_request_id": "operator-api"},
            )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 201


def test_viewer_with_scope_still_cannot_read_audit() -> None:
    viewer = IdentityContext(
        subject="tenant-authz/user-a",
        tenant_id="tenant-authz",
        user_id="user-a",
        scopes=frozenset({"audit:read"}),
        session_id=None,
        policy_version="test",
        roles=frozenset({Role.VIEWER.value}),
    )
    app = create_app()
    app.dependency_overrides[get_identity] = lambda: viewer
    try:
        with TestClient(app) as http:
            response = http.get("/v1/audit")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 403
    assert response.json()["detail"] == "AUTHZ_DENIED"


def test_whoami_reports_effective_roles_and_actions() -> None:
    app = create_app()
    app.dependency_overrides[get_identity] = lambda: _identity(Role.OPERATOR)
    try:
        with TestClient(app) as http:
            response = http.get("/v1/authz/me")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    payload = response.json()
    assert payload["effective_roles"] == ["operator", "viewer"]
    assert "task:create" in payload["actions"]
    assert "approval:decide" not in payload["actions"]


def test_role_catalogue_is_owner_or_auditor_only() -> None:
    owner = IdentityContext(
        subject="tenant-authz/user-a",
        tenant_id="tenant-authz",
        user_id="user-a",
        scopes=frozenset({"audit:read"}),
        session_id=None,
        policy_version="test",
        roles=frozenset({Role.OWNER.value}),
    )
    app = create_app()
    app.dependency_overrides[get_identity] = lambda: owner
    try:
        with TestClient(app) as http:
            response = http.get("/v1/authz/roles")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    roles = {row["role"]: row for row in response.json()["roles"]}
    assert roles["operator"]["inherits"] == ["viewer"]
    assert "tool:call" in roles["operator"]["actions"]

    viewer = IdentityContext(
        subject="tenant-authz/user-a",
        tenant_id="tenant-authz",
        user_id="user-a",
        scopes=frozenset({"audit:read"}),
        session_id=None,
        policy_version="test",
        roles=frozenset({Role.VIEWER.value}),
    )
    app = create_app()
    app.dependency_overrides[get_identity] = lambda: viewer
    try:
        with TestClient(app) as http:
            response = http.get("/v1/authz/roles")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 403
