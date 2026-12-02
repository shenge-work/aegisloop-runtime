"""Content-addressed artifacts with an ownership map that survives process restarts."""

import json
import os
from pathlib import Path

from aegisloop.application.ports import ArtifactStore
from aegisloop.domain.errors import ResourceNotFound
from aegisloop.infrastructure.artifacts import ArtifactRef
from aegisloop.security.identity import IdentityContext


class FileScopedArtifactStore:
    def __init__(self, inner: ArtifactStore, owners_path: Path) -> None:
        self._inner = inner
        self._path = owners_path
        self._owners: dict[str, list[str]] = {}
        if owners_path.exists():
            self._owners = json.loads(owners_path.read_text(encoding="utf-8"))

    def _flush(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._path.with_suffix(".tmp")
        temp.write_text(json.dumps(self._owners, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, self._path)

    async def put(self, identity: IdentityContext, data: bytes, media_type: str) -> ArtifactRef:
        ref = await self._inner.put(data, media_type)
        self._owners[ref.uri] = [identity.tenant_id, identity.user_id]
        self._flush()
        return ref

    async def get(self, identity: IdentityContext, uri: str) -> bytes:
        owner = self._owners.get(uri)
        if owner is None or not identity.owns(*owner):
            raise ResourceNotFound("artifact")
        return await self._inner.get(uri)
