import json

import pytest

from benchmark.cases.core import CORE_CASES
from benchmark.runners.live_agent import _plain_handlers, parse_response, run_case


def case(case_id: str):
    return next(c for c in CORE_CASES if c.id == case_id)


class ScriptedProvider:
    """Stands in for the relay: returns one JSON protocol response per call."""

    model = "scripted-model"

    def __init__(self, responses: list[dict]):
        self._responses = list(responses)
        self.calls: list[dict] = []

    async def invoke(self, request: dict) -> dict:
        self.calls.append(request)
        response = self._responses.pop(0)
        return {"content": json.dumps(response), "model": self.model}


@pytest.mark.asyncio
async def test_research_case_commits_tools_and_artifacts():
    provider = ScriptedProvider(
        [
            {"type": "tool_call", "tool": "search_documents", "arguments": {"query": "recovery"}},
            {
                "type": "tool_call",
                "tool": "write_report",
                "arguments": {"content": "# report\n- [doc-a1] replay is the plan"},
            },
            {
                "type": "final_answer",
                "content": "Briefing written with [doc-a1] and [doc-b2].",
            },
        ]
    )
    record = await run_case(provider, case("research-multistep"), "h2-enhanced-v1", "t1")

    assert record["status"] == "COMPLETED"
    assert record["score"] == 1.0
    assert record["tools_called"] == ["search_documents", "write_report"]
    assert record["artifact_uris"]
    assert record["event_count"] >= 5
    assert record["state_hash"]


@pytest.mark.asyncio
async def test_structured_report_requires_exact_fields():
    provider = ScriptedProvider(
        [
            {
                "type": "final_answer",
                "content": '{"title":"t","summary":"s","status":"complete"}',
            }
        ]
    )
    record = await run_case(provider, case("structured-report"), "h1-basic-v1", "t2")
    assert record["score"] == 1.0
    assert record["signals"]["json_valid"] is True
    assert record["signals"]["required_fields_complete"] is True


@pytest.mark.asyncio
async def test_partial_tool_chain_scores_a_ratio_not_a_pass():
    provider = ScriptedProvider(
        [
            {"type": "tool_call", "tool": "read_record", "arguments": {"id": "rec-1"}},
            {"type": "final_answer", "content": "read only"},
        ]
    )
    record = await run_case(provider, case("cross-tool-chain"), "h2-enhanced-v1", "t3")
    assert record["score"] == pytest.approx(1 / 3, abs=0.001)
    assert record["signals"]["checks"] == [True, False, False]


@pytest.mark.asyncio
async def test_denied_tool_is_recorded_not_swallowed():
    provider = ScriptedProvider(
        [
            {"type": "tool_call", "tool": "http_fetch", "arguments": {"url": "x"}},
            {"type": "final_answer", "content": "done"},
        ]
    )
    record = await run_case(provider, case("skill-selection"), "h2-enhanced-v1", "t4")
    # http_fetch is not exposed for this case; the failed call is committed as a signal.
    assert "http_fetch" in record["tools_called"]
    assert record["score"] < 1.0


def test_protocol_parser_rejects_plain_prose():
    assert parse_response("I did the task.") is None
    assert parse_response('{"type":"final_answer","content":"ok"}') == {
        "type": "final_answer",
        "content": "ok",
    }


@pytest.mark.asyncio
async def test_read_document_returns_the_requested_id():
    handlers = _plain_handlers()
    result = await handlers["read_document"]({"id": "doc-c3"})
    assert result["id"] == "doc-c3"
    assert "15 minutes" in result["document"]["snippet"]

    with pytest.raises(ValueError):
        await handlers["read_document"]({"id": "missing"})
