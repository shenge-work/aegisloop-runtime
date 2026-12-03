"""Skills load on selection, not on planning, and they load at a pinned version."""

import asyncio
import hashlib
import time
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Protocol

from aegisloop.domain.errors import DomainError
from aegisloop.skills.bm25 import rank as bm25_rank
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


@dataclass(slots=True, frozen=True)
class SkillSelection:
    manifest: SkillManifest
    score: float
    reason: str
    ranker: str = "bm25"
    matched: tuple[str, ...] = ()

    def to_event(self) -> dict[str, object]:
        return {
            "skill_id": self.manifest.id,
            "version": self.manifest.version,
            "score": self.score,
            "reason": self.reason,
            "ranker": self.ranker,
            "checksum": self.manifest.checksum,
            "description": self.manifest.description,
            "matched_terms": list(self.matched),
        }

    def to_prompt(self) -> dict[str, object]:
        return {
            "id": self.manifest.id,
            "version": self.manifest.version,
            "description": self.manifest.description,
            "score": self.score,
            "ranker": self.ranker,
        }


class SkillReranker(Protocol):
    """Optional external ranker. It only reorders BM25 candidates; it never loads."""

    available: bool

    async def rerank(
        self, query: str, candidates: list[SkillSelection]
    ) -> dict[str, float] | None: ...


class SkillSelector:
    """Planner sees summaries only. Instructions and tools stay behind the selection."""

    def __init__(
        self,
        *,
        reranker: SkillReranker | None = None,
        reranker_timeout_seconds: float = 3.0,
        reranker_cooldown_seconds: float = 60.0,
        limit: int = 3,
    ) -> None:
        self._reranker = reranker
        self._timeout = reranker_timeout_seconds
        self._cooldown = reranker_cooldown_seconds
        self._limit = limit
        self._cooldown_until = 0.0

    def shortlist(self, query: str, manifests: Iterable[SkillManifest]) -> list[dict[str, str]]:
        """Compatibility view: ranked metadata only, no score or body."""

        selections = self._bm25(query, list(manifests))
        return [selection.manifest.summary() for selection in selections]

    async def select(self, query: str, manifests: Iterable[SkillManifest]) -> list[SkillSelection]:
        selections = self._bm25(query, list(manifests))
        if not selections or self._reranker is None:
            return selections
        if not getattr(self._reranker, "available", True):
            return selections
        if time.monotonic() < self._cooldown_until:
            return selections

        try:
            ranking = await asyncio.wait_for(
                self._reranker.rerank(query, selections), timeout=self._timeout
            )
        except Exception:
            # One failure opens the circuit: no retry, fall back to BM25 for a while.
            self._cooldown_until = time.monotonic() + self._cooldown
            return selections
        if ranking is None:
            return selections

        by_id = {selection.manifest.id: selection for selection in selections}
        reranked: list[SkillSelection] = []
        for skill_id, score in ranking.items():
            selection = by_id.get(skill_id)
            if selection is None:
                continue
            reranked.append(
                replace(
                    selection,
                    score=round(float(score), 6),
                    reason=f"reranker:{selection.reason}",
                    ranker="reranker",
                )
            )
        return sorted(reranked, key=lambda item: (-item.score, item.manifest.id))[: self._limit]

    def _bm25(self, query: str, manifests: list[SkillManifest]) -> list[SkillSelection]:
        documents = {manifest.id: manifest.description for manifest in manifests}
        hits = bm25_rank(query, documents)
        by_id = {manifest.id: manifest for manifest in manifests}
        selections = [
            SkillSelection(
                manifest=by_id[hit.doc_id],
                score=hit.score,
                reason="bm25:" + "+".join(hit.matched[:3]),
                matched=hit.matched,
            )
            for hit in hits
            if hit.doc_id in by_id
        ]
        return selections[: self._limit]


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
