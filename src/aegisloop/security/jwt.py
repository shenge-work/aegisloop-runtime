"""HS256 JWT verification with issuer, audience and tenant mapping enforced server-side."""

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from aegisloop.domain.errors import DomainError
from aegisloop.security.identity import IdentityContext


class InvalidToken(DomainError):
    pass


def _decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def sign_hs256(payload: dict[str, Any], secret: str) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    head = base64.urlsafe_b64encode(json.dumps(header, separators=(",", ":")).encode()).rstrip(b"=")
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).rstrip(
        b"="
    )
    signing = head + b"." + body
    signature = hmac.new(secret.encode(), signing, hashlib.sha256).digest()
    return (signing + b"." + base64.urlsafe_b64encode(signature).rstrip(b"=")).decode()


@dataclass(slots=True, frozen=True)
class JwtVerifier:
    secret: str
    issuer: str
    audience: str
    tenant_map: dict[str, str]
    clock: Callable[[], float] = time.time

    def verify(self, token: str) -> IdentityContext:
        try:
            head, body, signature = token.split(".")
        except ValueError as exc:
            raise InvalidToken("token must have three segments") from exc
        expected = hmac.new(
            self.secret.encode(), f"{head}.{body}".encode(), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(_decode(signature), expected):
            raise InvalidToken("signature does not match")
        try:
            payload = json.loads(_decode(body))
        except (json.JSONDecodeError, ValueError) as exc:
            raise InvalidToken("payload is not json") from exc

        if payload.get("iss") != self.issuer:
            raise InvalidToken("issuer mismatch")
        audiences = payload.get("aud")
        if isinstance(audiences, str):
            audiences = [audiences]
        if self.audience not in (audiences or []):
            raise InvalidToken("audience mismatch")
        now = self.clock()
        if float(payload.get("exp", 0)) <= now:
            raise InvalidToken("token expired")
        if "nbf" in payload and float(payload["nbf"]) > now:
            raise InvalidToken("token not yet valid")

        claim = payload.get("tenant")
        tenant_id = self.tenant_map.get(claim)
        if not tenant_id:
            raise InvalidToken("unknown tenant claim")
        scopes = payload.get("scope", "")
        if isinstance(scopes, str):
            scopes = scopes.split()
        subject = payload.get("sub")
        if not subject:
            raise InvalidToken("missing subject")
        return IdentityContext(
            subject=subject,
            tenant_id=tenant_id,
            user_id=subject,
            scopes=frozenset(scopes),
            session_id=payload.get("sid"),
            policy_version=str(payload.get("policy_version", "jwt-v1")),
        )
