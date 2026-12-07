"""Artifact storage. Large model/tool output lives here, not in the event log."""

import asyncio
import hashlib
from pathlib import Path

from aegisloop.application.ports import ArtifactStore
from aegisloop.domain.errors import Forbidden, ResourceNotFound
from aegisloop.domain.models import ArtifactRef
from aegisloop.security.authz import Authorizer, AuthzAction
from aegisloop.security.identity import IdentityContext

_SCHEME = "local://"

_SUFFIXES = {
    "application/json": ".json",
    "text/plain": ".txt",
    "text/markdown": ".md",
}


class InMemoryArtifactStore(ArtifactStore):
    def __init__(self) -> None:
        self._blobs: dict[str, bytes] = {}

    async def put(self, data: bytes, media_type: str) -> ArtifactRef:
        sha = hashlib.sha256(data).hexdigest()
        uri = f"mem://{sha}"
        self._blobs[uri] = data
        return ArtifactRef(uri=uri, sha256=sha, size=len(data), media_type=media_type)

    async def get(self, uri: str) -> bytes:
        return self._blobs[uri]

    def list_uris(self) -> list[str]:
        """Registered artifact URIs, in insertion order; never raises on empty."""

        return list(self._blobs)


class LocalArtifactStore(ArtifactStore):
    """Content-addressed files on disk; a development stand-in for object storage."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._root.mkdir(parents=True, exist_ok=True)

    async def put(self, data: bytes, media_type: str) -> ArtifactRef:
        sha = hashlib.sha256(data).hexdigest()
        suffix = _SUFFIXES.get(media_type, ".bin")
        path = self._root / sha[:2] / f"{sha}{suffix}"
        await asyncio.to_thread(self._write_once, path, data)
        return ArtifactRef(
            uri=f"{_SCHEME}{sha}{suffix}",
            sha256=sha,
            size=len(data),
            media_type=media_type,
        )

    async def get(self, uri: str) -> bytes:
        if not uri.startswith(_SCHEME):
            raise ValueError(f"Unsupported artifact uri {uri}")
        relative = uri[len(_SCHEME) :]
        path = self._root / relative[:2] / relative
        return await asyncio.to_thread(path.read_bytes)

    @staticmethod
    def _write_once(path: Path, data: bytes) -> None:
        if path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


class ScopedArtifactStore:
    """Artifacts are content addressed, so ownership rides alongside the uri.

    Storage alone cannot answer "may this caller read it"; this wrapper is the only
    place that can. Ownership is kept in process for the demo; a durable grant table
    belongs in the same migration as the object store.
    """

    def __init__(self, inner: ArtifactStore, *, authorizer: Authorizer | None = None) -> None:
        self._inner = inner
        self._owners: dict[str, tuple[str, str]] = {}
        self._authorizer = authorizer

    async def put(self, identity: IdentityContext, data: bytes, media_type: str) -> ArtifactRef:
        ref = await self._inner.put(data, media_type)
        self._owners[ref.uri] = (identity.tenant_id, identity.user_id)
        return ref

    async def get(self, identity: IdentityContext, uri: str) -> bytes:
        owner = self._owners.get(uri)
        if owner is None or not identity.owns(*owner):
            raise ResourceNotFound("artifact")
        if self._authorizer is not None:
            decision = self._authorizer.authorize(
                identity,
                AuthzAction.ARTIFACT_READ,
                resource={"tenant_id": owner[0], "user_id": owner[1], "id": uri},
            )
            if not decision.allowed:
                raise Forbidden("AUTHZ_DENIED")
        return await self._inner.get(uri)


__all__ = ["InMemoryArtifactStore", "LocalArtifactStore", "ScopedArtifactStore"]
