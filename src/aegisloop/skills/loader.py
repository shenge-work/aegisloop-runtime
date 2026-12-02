"""Skills load on selection, not on planning, and they load at a pinned version."""

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from aegisloop.domain.errors import DomainError
from aegisloop.skills.manifest import SkillManifest


class SkillIntegrityError(DomainError):
    pass


class SkillPublisher(Protocol):
    async def instructions(self, skill_id: str, version: str) -> str: ...


class InMemorySkillPublisher:
    def __init__(self) -> None:
        self._bodies: dict[tuple[str, str], str] = {}

    def publish(self, skill_id: str, version: str, body: str) -> str:
        self._bodies[(skill_id, version)] = body
        return "sha256:" + hashlib.sha256(body.encode()).hexdigest()

    async def instructions(self, skill_id: str, version: str) -> str:
        try:
            return self._bodies[(skill_id, version)]
        except KeyError as exc:
            raise SkillIntegrityError(f"{skill_id}@{version} is not published") from exc


class SkillSelector:
    """Planner sees summaries only. Instructions and tools stay behind the selection."""

    def shortlist(self, query: str, manifests: Iterable[SkillManifest]) -> list[dict[str, str]]:
        words = {word for word in query.lower().split() if word}
        ranked = [
            manifest
            for manifest in manifests
            if words & set(manifest.description.lower().split()) or words & {manifest.id.lower()}
        ]
        return [manifest.summary() for manifest in ranked]


@dataclass(slots=True, frozen=True)
class LoadedSkill:
    manifest: SkillManifest
    instructions: str


class SkillLoader:
    def __init__(self, publisher: SkillPublisher) -> None:
        self._publisher = publisher

    async def load(self, manifest: SkillManifest) -> LoadedSkill:
        body = await self._publisher.instructions(manifest.id, manifest.version)
        digest = "sha256:" + hashlib.sha256(body.encode()).hexdigest()
        if digest != manifest.checksum.lower():
            raise SkillIntegrityError(
                f"{manifest.id}@{manifest.version} content does not match its manifest"
            )
        return LoadedSkill(manifest=manifest, instructions=body)
