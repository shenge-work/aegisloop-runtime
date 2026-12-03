"""BM25 skill selection is deterministic, bounded and falls back without retrying."""

import asyncio
import time

from aegisloop.skills.bm25 import tokenize
from aegisloop.skills.loader import SkillSelector
from aegisloop.skills.manifest import SkillManifest


def _manifest(skill_id: str, description: str) -> SkillManifest:
    return SkillManifest(
        id=skill_id,
        version="1.0.0",
        description=description,
        entrypoint=f"skills/{skill_id}.md",
        checksum="sha256:" + "a" * 64,
    )


def test_cjk_is_indexed_as_bigrams() -> None:
    tokens = tokenize("总结长文档")
    assert tokens == ["总结", "结长", "长文", "文档"]


async def test_bm25_ranks_description_matches_in_id_order_on_ties() -> None:
    selector = SkillSelector(limit=3)
    manifests = [
        _manifest("b-summary", "summarize long documents"),
        _manifest("a-summary", "summarize long documents"),
        _manifest("translate", "translate text between languages"),
    ]

    selections = await selector.select("summarize this paper", manifests)

    assert [item.manifest.id for item in selections] == ["a-summary", "b-summary"]
    assert all(item.ranker == "bm25" for item in selections)
    assert all(item.score > 0 for item in selections)


async def test_no_match_returns_empty_and_shortlist_stays_metadata_only() -> None:
    selector = SkillSelector()
    manifests = [_manifest("summarize", "summarize long documents")]

    assert await selector.select("deploy a cluster", manifests) == []
    assert selector.shortlist("summarize this", manifests) == [
        {"id": "summarize", "version": "1.0.0", "description": "summarize long documents"}
    ]


async def test_limit_bounds_the_shortlist() -> None:
    manifests = [_manifest(f"skill-{index}", "alpha beta gamma") for index in range(5)]
    selections = await SkillSelector(limit=2).select("alpha", manifests)
    assert len(selections) == 2


class _Reranker:
    available = True

    def __init__(self, *, fail: bool = False) -> None:
        self.calls = 0
        self._fail = fail

    async def rerank(self, _query, candidates):
        self.calls += 1
        if self._fail:
            raise RuntimeError("rank service down")
        return {candidates[-1].manifest.id: 9.0}


async def test_reranker_reorders_candidates_and_is_recorded() -> None:
    manifests = [
        _manifest("first", "summarize long documents"),
        _manifest("second", "summarize long reports"),
    ]
    reranker = _Reranker()
    selections = await SkillSelector(reranker=reranker).select("summarize", manifests)

    assert reranker.calls == 1
    assert selections[0].manifest.id == "second"
    assert selections[0].ranker == "reranker"
    assert selections[0].score == 9.0


async def test_reranker_failure_falls_back_and_opens_one_cooldown() -> None:
    manifests = [_manifest("summarize", "summarize long documents")]
    reranker = _Reranker(fail=True)
    selector = SkillSelector(reranker=reranker, reranker_cooldown_seconds=10)

    first = await selector.select("summarize", manifests)
    second = await selector.select("summarize", manifests)

    assert first[0].ranker == "bm25"
    assert second[0].ranker == "bm25"
    assert reranker.calls == 1


async def test_missing_reranker_key_skips_without_a_call() -> None:
    class _NoKey:
        available = False

        async def rerank(self, _query, _candidates):  # pragma: no cover - must not run
            raise AssertionError("reranker must not be called without a key")

    selections = await SkillSelector(reranker=_NoKey()).select(
        "summarize", [_manifest("summarize", "summarize long documents")]
    )
    assert selections[0].ranker == "bm25"


async def test_slow_reranker_times_out_and_falls_back() -> None:
    class _Slow:
        available = True

        async def rerank(self, _query, _candidates):
            await asyncio.sleep(5)
            return {}

    selector = SkillSelector(reranker=_Slow(), reranker_timeout_seconds=0.05)
    started = time.monotonic()
    selections = await selector.select(
        "summarize", [_manifest("summarize", "summarize long documents")]
    )

    assert time.monotonic() - started < 1.0
    assert selections[0].ranker == "bm25"
