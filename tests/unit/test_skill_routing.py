"""Deterministic skill routing: mention > keyword > always-on, with a hard token cap."""

import pytest

from aegisloop.skills.loader import SkillNotFound, SkillSelector
from aegisloop.skills.manifest import SkillManifest


def _manifest(skill_id: str, description: str, **overrides) -> SkillManifest:
    return SkillManifest(
        id=skill_id,
        version="1.0.0",
        description=description,
        entrypoint=f"skills/{skill_id}.md",
        checksum="sha256:" + "a" * 64,
        **overrides,
    )


async def test_mention_pins_a_skill_even_when_keywords_do_not_match() -> None:
    manifests = [
        _manifest("deploy", "deploy a service", routing="pinned"),
        _manifest("summarize", "summarize long documents"),
    ]
    selections = await SkillSelector().select("please #deploy this cluster", manifests)

    assert selections[0].manifest.id == "deploy"
    assert selections[0].channel == "pinned"
    assert selections[0].ranker == "exact"


async def test_keyword_channel_is_the_only_bm25_candidate_set() -> None:
    manifests = [
        _manifest("notes", "summarize long documents"),
        _manifest("always", "summarize always", routing="always_on"),
        _manifest("manual", "summarize only manually", routing="pinned"),
    ]
    selections = await SkillSelector(always_on_token_budget=0).select("summarize", manifests)

    assert [item.manifest.id for item in selections] == ["notes"]
    assert selections[0].channel == "keyword"


async def test_always_on_respects_the_token_budget() -> None:
    manifests = [
        _manifest("house-a", "house rules a", routing="always_on"),
        _manifest("house-b", "house rules b", routing="always_on"),
        _manifest("house-c", "house rules c", routing="always_on"),
    ]
    costs = {("house-a", "1.0.0"): 100, ("house-b", "1.0.0"): 100, ("house-c", "1.0.0"): 100}
    selections = await SkillSelector(always_on_token_budget=150, instruction_tokens=costs).select(
        "unrelated", manifests
    )

    assert [item.manifest.id for item in selections] == ["house-a"]
    assert selections[0].context_tokens == 100
    assert selections[0].to_event()["channel"] == "always_on"


async def test_unknown_mention_fails_closed() -> None:
    manifests = [_manifest("known", "known skill")]
    with pytest.raises(SkillNotFound, match="missing"):
        await SkillSelector().select("#missing", manifests)


def test_shortlist_keeps_metadata_only() -> None:
    manifests = [_manifest("known", "known skill")]
    assert SkillSelector().shortlist("#known", manifests) == [
        {"id": "known", "version": "1.0.0", "description": "known skill"}
    ]
