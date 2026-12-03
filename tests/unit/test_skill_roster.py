"""Roster loading fails closed; the HTTP reranker speaks one small contract."""

import hashlib
import json

import httpx
import pytest

from aegisloop.skills.reranker import HttpSkillReranker
from aegisloop.skills.roster import SkillRosterError, load_skill_catalog, load_skill_roster


def _row(skill_id: str = "summarize") -> dict:
    return {
        "id": skill_id,
        "version": "1.0.0",
        "description": "summarize long documents",
        "entrypoint": "skills/summarize.md",
        "checksum": "sha256:" + "a" * 64,
    }


def test_empty_path_means_no_roster() -> None:
    assert load_skill_roster("") == []


def test_roster_round_trip_and_duplicate_refusal(tmp_path) -> None:
    path = tmp_path / "roster.json"
    path.write_text(json.dumps([_row()]))
    assert [manifest.id for manifest in load_skill_roster(str(path))] == ["summarize"]

    path.write_text(json.dumps([_row(), _row()]))
    with pytest.raises(SkillRosterError):
        load_skill_roster(str(path))


def test_bad_json_and_non_array_are_refused(tmp_path) -> None:
    path = tmp_path / "roster.json"
    path.write_text("{")
    with pytest.raises(SkillRosterError):
        load_skill_roster(str(path))
    path.write_text("{}")
    with pytest.raises(SkillRosterError):
        load_skill_roster(str(path))


async def test_http_reranker_without_key_skips() -> None:
    reranker = HttpSkillReranker(url="https://rank.example/rpc", api_key="")
    assert reranker.available is False
    assert await reranker.rerank("q", []) is None


async def test_http_reranker_posts_candidates_and_parses_ranking() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ranking": [{"id": "b", "score": 3.5}]})

    reranker = HttpSkillReranker(
        url="https://rank.example/rpc",
        api_key="secret",
        transport=httpx.MockTransport(handler),
    )
    from aegisloop.skills.loader import SkillSelection
    from aegisloop.skills.manifest import SkillManifest

    candidate = SkillSelection(
        manifest=SkillManifest.model_validate(_row("a")),
        score=1.0,
        reason="bm25:a",
        matched=("a",),
    )
    ranking = await reranker.rerank("summarize", [candidate])

    assert ranking == {"b": 3.5}
    assert seen["auth"] == "Bearer secret"
    assert seen["body"]["query"] == "summarize"
    assert seen["body"]["candidates"][0]["id"] == "a"


async def test_http_reranker_bad_shape_returns_none() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": []})

    reranker = HttpSkillReranker(
        url="https://rank.example/rpc",
        api_key="secret",
        transport=httpx.MockTransport(handler),
    )
    assert await reranker.rerank("q", []) is None


def test_roster_with_instructions_builds_a_verifying_publisher(tmp_path) -> None:
    body = "Summarize with three bullets.\n"
    row = _row()
    row["instructions"] = body
    row["checksum"] = "sha256:" + hashlib.sha256(body.encode()).hexdigest()
    path = tmp_path / "roster.json"
    path.write_text(json.dumps([row]))

    catalog = load_skill_catalog(str(path))

    assert catalog.publisher is not None
    assert catalog.manifests[0].checksum == row["checksum"]


def test_roster_instruction_checksum_mismatch_fails_closed(tmp_path) -> None:
    row = _row()
    row["instructions"] = "tampered"
    path = tmp_path / "roster.json"
    path.write_text(json.dumps([row]))

    with pytest.raises(SkillRosterError):
        load_skill_catalog(str(path))


def test_roster_prices_always_on_instructions_and_keeps_routing(tmp_path) -> None:
    body = "Always answer with a short citation.\n"
    row = _row("house-style")
    row.update(
        {
            "routing": "always_on",
            "kind": "expert",
            "instructions": body,
            "checksum": "sha256:" + hashlib.sha256(body.encode()).hexdigest(),
        }
    )
    path = tmp_path / "roster.json"
    path.write_text(json.dumps([row]))

    catalog = load_skill_catalog(str(path))

    assert catalog.manifests[0].routing == "always_on"
    assert catalog.manifests[0].kind == "expert"
    assert catalog.instruction_tokens[("house-style", "1.0.0")] == max(1, len(body) // 4)
