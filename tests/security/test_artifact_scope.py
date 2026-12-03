"""Artifacts are readable only by the identity that stored them."""

import pytest

from aegisloop.domain.errors import ResourceNotFound
from aegisloop.infrastructure.artifacts import LocalArtifactStore, ScopedArtifactStore
from aegisloop.security.identity import IdentityContext


def _identity(user: str) -> IdentityContext:
    return IdentityContext(user, "tenant-a", user, frozenset(), None, "v1")


async def test_owner_can_read_and_others_cannot(tmp_path) -> None:
    store = ScopedArtifactStore(LocalArtifactStore(tmp_path / "artifacts"))
    owner = _identity("user-a")
    ref = await store.put(owner, b"secret report", "text/plain")

    assert await store.get(owner, ref.uri) == b"secret report"

    stranger = _identity("user-b")
    with pytest.raises(ResourceNotFound):
        await store.get(stranger, ref.uri)


async def test_unknown_uri_and_foreign_uri_answer_the_same(tmp_path) -> None:
    store = ScopedArtifactStore(LocalArtifactStore(tmp_path / "artifacts"))
    owner = _identity("user-a")
    ref = await store.put(owner, b"payload", "text/plain")

    stranger = _identity("user-b")
    for uri in ("local://" + "0" * 64, ref.uri):
        with pytest.raises(ResourceNotFound):
            await store.get(stranger, uri)


def _role_identity(user: str, role: str) -> IdentityContext:
    return IdentityContext(
        f"tenant-a/{user}",
        "tenant-a",
        user,
        frozenset(),
        None,
        "v1",
        frozenset({role}),
    )


async def test_artifact_read_requires_the_artifact_action(tmp_path) -> None:
    from aegisloop.domain.errors import Forbidden
    from aegisloop.security.authz import Authorizer

    store = ScopedArtifactStore(LocalArtifactStore(tmp_path / "artifacts"), authorizer=Authorizer())
    owner = _role_identity("user-a", "owner")
    ref = await store.put(owner, b"report", "text/plain")
    assert await store.get(owner, ref.uri) == b"report"

    approver = _role_identity("user-a", "approver")
    with pytest.raises(Forbidden, match="AUTHZ_DENIED"):
        await store.get(approver, ref.uri)
