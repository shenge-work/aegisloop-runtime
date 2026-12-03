"""Identity resolution: production only accepts verified JWTs, never the local token."""

import secrets

from aegisloop.core.config import Settings
from aegisloop.security.authz import (
    Role,
    parse_group_role_map,
    parse_role_map,
    roles_from_claims,
)
from aegisloop.security.identity import IdentityContext
from aegisloop.security.jwt import InvalidToken, JwtVerifier


def parse_tenant_map(raw: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for pair in filter(None, (item.strip() for item in raw.split(","))):
        claim, _, tenant = pair.partition(":")
        if claim and tenant:
            mapping[claim.strip()] = tenant.strip()
    return mapping


def build_verifier(settings: Settings) -> JwtVerifier:
    if not settings.jwt_secret:
        raise InvalidToken("JWT verification is not configured")
    return JwtVerifier(
        secret=settings.jwt_secret,
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
        tenant_map=parse_tenant_map(settings.jwt_tenant_map),
        role_map=parse_role_map(settings.authz_role_map),
        group_map=parse_group_role_map(settings.authz_group_role_map),
    )


def resolve_identity(settings: Settings, token: str | None) -> IdentityContext:
    if settings.app_env == "production":
        if token is None:
            raise InvalidToken("a bearer token is required")
        identity = build_verifier(settings).verify(token)
        if not identity.roles:
            mapped = roles_from_claims(
                identity.subject, None, parse_role_map(settings.authz_role_map)
            )
            if mapped:
                identity = type(identity)(
                    subject=identity.subject,
                    tenant_id=identity.tenant_id,
                    user_id=identity.user_id,
                    scopes=identity.scopes,
                    session_id=identity.session_id,
                    policy_version=identity.policy_version,
                    roles=frozenset(role.value for role in mapped),
                )
        return identity

    if not settings.allow_local_token:
        raise InvalidToken("local token is disabled")
    if token is None or not secrets.compare_digest(token, settings.local_dev_token):
        raise InvalidToken("valid local development credentials required")
    return IdentityContext(
        subject="local-dev-subject",
        tenant_id=settings.local_tenant_id,
        user_id=settings.local_user_id,
        scopes=frozenset(
            {
                "tasks:read",
                "tasks:write",
                "benchmark:write",
                "usage:read",
                "audit:read",
                "tenants:read",
                "tenants:admin",
                "triggers:read",
                "triggers:write",
            }
        ),
        session_id=None,
        policy_version="local-v1",
        roles=frozenset({Role.OWNER.value}),
    )
