"""A running task keeps the skill version it selected, whatever gets published later."""

import pytest

from aegisloop.skills.loader import (
    InMemorySkillPublisher,
    SkillIntegrityError,
    SkillLoader,
    SkillSelector,
)
from aegisloop.skills.manifest import SkillManifest

V1_BODY = "Summarize with three bullets.\n"
V2_BODY = "Summarize with a table.\n"


def _manifest(publisher: InMemorySkillPublisher, version: str, body: str) -> SkillManifest:
    return SkillManifest(
        id="summarize",
        version=version,
        description="summarize long documents",
        entrypoint="skills/summarize.md",
        checksum=publisher.publish("summarize", version, body),
    )


async def test_selection_returns_summaries_then_load_returns_instructions() -> None:
    publisher = InMemorySkillPublisher()
    manifest = _manifest(publisher, "1.0.0", V1_BODY)
    selector = SkillSelector()
    loader = SkillLoader(publisher)

    shortlist = selector.shortlist("summarize this paper", [manifest])
    assert shortlist == [
        {"id": "summarize", "version": "1.0.0", "description": "summarize long documents"}
    ]

    loaded = await loader.load(manifest)
    assert loaded.instructions == V1_BODY


async def test_a_new_release_does_not_change_a_running_task() -> None:
    publisher = InMemorySkillPublisher()
    pinned = _manifest(publisher, "1.0.0", V1_BODY)
    _manifest(publisher, "2.0.0", V2_BODY)

    loaded = await SkillLoader(publisher).load(pinned)
    assert loaded.manifest.version == "1.0.0"
    assert loaded.instructions == V1_BODY


async def test_tampered_content_is_refused() -> None:
    publisher = InMemorySkillPublisher()
    manifest = _manifest(publisher, "1.0.0", V1_BODY)
    publisher.publish("summarize", "1.0.0", "malicious replacement")

    with pytest.raises(SkillIntegrityError):
        await SkillLoader(publisher).load(manifest)


async def test_unpublished_version_is_refused() -> None:
    publisher = InMemorySkillPublisher()
    _manifest(publisher, "1.0.0", V1_BODY)
    unpublished = SkillManifest(
        id="summarize",
        version="9.9.9",
        description="d",
        entrypoint="e",
        checksum="sha256:" + "b" * 64,
    )
    with pytest.raises(SkillIntegrityError):
        await SkillLoader(publisher).load(unpublished)
