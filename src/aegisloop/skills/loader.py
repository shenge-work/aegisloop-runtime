"""Skills load on selection, not on planning, and they load at a pinned version."""

import asyncio
import hashlib
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Protocol

from aegisloop.domain.errors import DomainError
from aegisloop.skills.bm25 import rank as bm25_rank
from aegisloop.skills.manifest import SkillManifest


class SkillIntegrityError(DomainError):
    pass


class SkillRoutingError(DomainError):
    """A deterministic route failed and the caller must fail closed."""


class SkillNotFound(SkillRoutingError):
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
    channel: str = "keyword"
    context_tokens: int = 0

    def to_event(self) -> dict[str, object]:
        return {
            "skill_id": self.manifest.id,
            "version": self.manifest.version,
            "kind": self.manifest.kind,
            "score": self.score,
            "reason": self.reason,
            "ranker": self.ranker,
            "channel": self.channel,
            "context_tokens": self.context_tokens,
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
            "channel": self.channel,
            "context_tokens": self.context_tokens,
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
        always_on_token_budget: int = 400,
        instruction_tokens: Mapping[tuple[str, str], int] | None = None,
    ) -> None:
        self._reranker = reranker
        self._timeout = reranker_timeout_seconds
        self._cooldown = reranker_cooldown_seconds
        self._limit = limit
        self._always_on_budget = max(0, always_on_token_budget)
        self._instruction_tokens = dict(instruction_tokens or {})
        self._cooldown_until = 0.0

    def shortlist(self, query: str, manifests: Iterable[SkillManifest]) -> list[dict[str, str]]:
        """Compatibility view: routed metadata only, no score or body."""

        selections = self._route(query, list(manifests))
        return [selection.manifest.summary() for selection in selections]

    async def select(self, query: str, manifests: Iterable[SkillManifest]) -> list[SkillSelection]:
        pinned, always_on, keyword = self._route_parts(query, list(manifests))
        if not keyword or self._reranker is None:
            return [*pinned, *always_on, *keyword]
        if not getattr(self._reranker, "available", True):
            return [*pinned, *always_on, *keyword]
        if time.monotonic() < self._cooldown_until:
            return [*pinned, *always_on, *keyword]

        try:
            ranking = await asyncio.wait_for(
                self._reranker.rerank(query, keyword), timeout=self._timeout
            )
        except Exception:
            # One failure opens the circuit: no retry, fall back to BM25 for a while.
            self._cooldown_until = time.monotonic() + self._cooldown
            return [*pinned, *always_on, *keyword]
        if ranking is None:
            return [*pinned, *always_on, *keyword]

        by_id = {selection.manifest.id: selection for selection in keyword}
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
        ordered = sorted(reranked, key=lambda item: (-item.score, item.manifest.id))
        return [*pinned, *always_on, *ordered[: self._limit]]

    def _route(self, query: str, manifests: list[SkillManifest]) -> list[SkillSelection]:
        pinned, always_on, keyword = self._route_parts(query, manifests)
        return [*pinned, *always_on, *keyword]

    def _route_parts(
        self, query: str, manifests: list[SkillManifest]
    ) -> tuple[list[SkillSelection], list[SkillSelection], list[SkillSelection]]:
        by_id = {manifest.id: manifest for manifest in manifests}
        mentioned = _mentions(query)
        for skill_id in mentioned:
            if skill_id not in by_id:
                raise SkillNotFound(f"skill '{skill_id}' is not in the roster")

        pinned: list[SkillSelection] = []
        for skill_id in mentioned:
            if skill_id in by_id:
                manifest = by_id[skill_id]
                pinned.append(
                    SkillSelection(
                        manifest=manifest,
                        score=1.0,
                        reason=f"pinned:{skill_id}",
                        ranker="exact",
                        channel="pinned",
                        context_tokens=self._tokens(manifest),
                    )
                )

        named = set(mentioned)
        always_on: list[SkillSelection] = []
        used = 0
        for manifest in sorted(manifests, key=lambda item: item.id):
            if manifest.routing != "always_on" or manifest.id in named:
                continue
            cost = self._tokens(manifest)
            if used + cost > self._always_on_budget:
                continue
            used += cost
            always_on.append(
                SkillSelection(
                    manifest=manifest,
                    score=1.0,
                    reason="always_on",
                    ranker="always_on",
                    channel="always_on",
                    context_tokens=cost,
                )
            )

        keyword_manifests = [
            manifest
            for manifest in manifests
            if manifest.routing == "keyword" and manifest.id not in named
        ]
        keyword = self._bm25(query, keyword_manifests)
        return pinned, always_on, keyword

    def _tokens(self, manifest: SkillManifest) -> int:
        declared = self._instruction_tokens.get((manifest.id, manifest.version))
        if declared is not None:
            return int(declared)
        # A roster without bodies cannot price the exact bytes; use metadata as a floor.
        return max(1, len(manifest.description) // 4)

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


_MENTION = re.compile(r"#([A-Za-z0-9_.-]+)")


def _mentions(query: str) -> list[str]:
    seen: dict[str, None] = {}
    for match in _MENTION.finditer(query):
        seen.setdefault(match.group(1), None)
    return list(seen)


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
