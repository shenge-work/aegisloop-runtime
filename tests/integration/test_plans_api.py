"""Plan API: propose with the creator, decide with a different approver."""

from fastapi.testclient import TestClient

from aegisloop.api.app import create_app
from aegisloop.api.dependencies import get_identity
from aegisloop.security.authz import Role
from aegisloop.security.identity import IdentityContext


def _identity(user_id: str, role: Role, scopes: set[str]) -> IdentityContext:
    return IdentityContext(
        subject=f"tenant-plan/{user_id}",
        tenant_id="tenant-plan",
        user_id=user_id,
        scopes=frozenset(scopes),
        session_id=None,
        policy_version="test",
        roles=frozenset({role.value}),
    )


def test_plan_api_dispatches_after_a_separate_approval() -> None:
    app = create_app()
    state = {
        "identity": _identity(
            "user-a", Role.OWNER, {"tasks:write", "plans:write", "approvals:decide"}
        )
    }
    app.dependency_overrides[get_identity] = lambda: state["identity"]
    try:
        with TestClient(app) as http:
            created = http.post(
                "/v1/plans",
                json={"goal": "prepare release", "steps": [{"title": "collect evidence"}]},
            )
            assert created.status_code == 201, created.text
            plan = created.json()
            assert plan["status"] == "PENDING"

            self_decide = http.post(f"/v1/plans/{plan['id']}/decision", json={"approve": True})
            assert self_decide.status_code == 403
            assert self_decide.json()["detail"] == "AUTHZ_DENIED"

            state["identity"] = _identity("user-b", Role.APPROVER, {"approvals:decide"})
            decided = http.post(
                f"/v1/plans/{plan['id']}/decision",
                json={"approve": True, "message": "lgtm"},
            )
            assert decided.status_code == 200, decided.text
            payload = decided.json()
            assert payload["status"] == "DISPATCHED"
            assert payload["task_id"]
            assert payload["result"]["status"] == "PENDING"

            fetched = http.get(f"/v1/plans/{plan['id']}")
            assert fetched.status_code == 200
            assert fetched.json()["task_id"] == payload["task_id"]
    finally:
        app.dependency_overrides.clear()
