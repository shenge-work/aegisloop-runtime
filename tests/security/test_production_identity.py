"""Production identity: only a verified JWT, never the local token."""

import time

import pytest

from aegisloop.core.config import Settings
from aegisloop.security.authz import Authorizer, Role
from aegisloop.security.jwt import InvalidToken, JwtVerifier, sign_hs256
from aegisloop.security.provider import parse_tenant_map, resolve_identity

SECRET = "test-secret"
ISSUER = "https://issuer.test"
AUDIENCE = "aegisloop-runtime"
NOW = 1_780_000_000


def _settings() -> Settings:
    return Settings(
        app_env="production",
        jwt_secret=SECRET,
        jwt_issuer=ISSUER,
        jwt_audience=AUDIENCE,
        jwt_tenant_map="claim-a:tenant-a",
    )


def _token(**overrides) -> str:
    payload = {
        "sub": "user-a",
        "tenant": "claim-a",
        "scope": "tasks:read tasks:write",
        "iss": ISSUER,
        "aud": AUDIENCE,
        "exp": NOW + 60,
        "policy_version": "p-2026-12",
    }
    payload.update(overrides)
    return sign_hs256(payload, SECRET)


def test_valid_token_resolves_mapped_tenant() -> None:
    verifier = JwtVerifier(SECRET, ISSUER, AUDIENCE, {"claim-a": "tenant-a"}, clock=lambda: NOW)
    identity = verifier.verify(_token())
    assert identity.tenant_id == "tenant-a"
    assert identity.user_id == "user-a"
    assert identity.scopes == frozenset({"tasks:read", "tasks:write"})
    assert identity.policy_version == "p-2026-12"


def test_expired_token_is_refused() -> None:
    verifier = JwtVerifier(SECRET, ISSUER, AUDIENCE, {"claim-a": "tenant-a"}, clock=lambda: NOW)
    with pytest.raises(InvalidToken):
        verifier.verify(_token(exp=NOW - 1))


def test_wrong_audience_is_refused() -> None:
    verifier = JwtVerifier(SECRET, ISSUER, AUDIENCE, {"claim-a": "tenant-a"}, clock=lambda: NOW)
    with pytest.raises(InvalidToken):
        verifier.verify(_token(aud="some-other-service"))


def test_bad_signature_is_refused() -> None:
    verifier = JwtVerifier(SECRET, ISSUER, AUDIENCE, {"claim-a": "tenant-a"}, clock=lambda: NOW)
    token = _token()
    head, body, signature = token.split(".")
    with pytest.raises(InvalidToken):
        verifier.verify(f"{head}.{body}.{signature[:-2]}AA")


def test_unknown_tenant_claim_is_refused() -> None:
    verifier = JwtVerifier(SECRET, ISSUER, AUDIENCE, {"claim-a": "tenant-a"}, clock=lambda: NOW)
    with pytest.raises(InvalidToken):
        verifier.verify(_token(tenant="claim-z"))


def test_production_rejects_the_local_token() -> None:
    with pytest.raises(InvalidToken):
        resolve_identity(_settings(), "local-dev-token")
    with pytest.raises(InvalidToken):
        resolve_identity(_settings(), None)


def test_production_requires_configuration() -> None:
    with pytest.raises(InvalidToken):
        resolve_identity(Settings(app_env="production"), _token())


def test_local_mode_still_accepts_its_token() -> None:
    identity = resolve_identity(Settings(app_env="local"), "local-dev-token")
    assert identity.user_id == "demo-user"
    assert parse_tenant_map("a:t1, b:t2") == {"a": "t1", "b": "t2"}
    assert time.time() > 0


def test_oidc_groups_map_to_roles_without_a_roles_claim() -> None:
    verifier = JwtVerifier(
        SECRET,
        ISSUER,
        AUDIENCE,
        {"claim-a": "tenant-a"},
        clock=lambda: NOW,
        group_map={"ops": frozenset({Role.OPERATOR})},
    )
    identity = verifier.verify(_token(groups=["ops", "everyone"]))
    assert identity.roles == frozenset({"operator"})
    assert Authorizer().effective_roles(identity) == frozenset({Role.OPERATOR, Role.VIEWER})
