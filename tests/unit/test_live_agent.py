import json

import pytest

from aegisloop.domain.errors import ToolInputError
from aegisloop.infrastructure.artifacts import InMemoryArtifactStore
from benchmark.cases.core import CORE_CASES
from benchmark.runners.live_agent import (
    _artifact_tools,
    _plain_handlers,
    parse_response,
    run_case,
)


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


@pytest.mark.asyncio
async def test_invalid_artifact_uri_raises_structured_error_without_storing():
    artifacts = InMemoryArtifactStore()
    _read_large, _write_report, read_artifact = _artifact_tools(artifacts, offload=False)

    with pytest.raises(ToolInputError) as exc_info:
        await read_artifact({"uri": "doc-a1"})

    err = exc_info.value
    assert err.code == "ARTIFACT_URI_INVALID"
    payload = err.to_payload()
    assert payload["expected_format"].startswith("mem://")
    assert payload["details"]["provided"] == "doc-a1"
    assert payload["details"]["available_count"] == 0
    # 非法 URI 不得产生任何产物条目。
    assert artifacts.list_uris() == []


@pytest.mark.asyncio
async def test_valid_artifact_uri_reads_back():
    artifacts = InMemoryArtifactStore()
    _read_large, _write_report, read_artifact = _artifact_tools(artifacts, offload=False)
    ref = await artifacts.put(b"# hello", "text/markdown")

    result = await read_artifact({"uri": ref.uri})

    assert result["uri"] == ref.uri
    assert result["bytes"] == len(b"# hello")
    assert result["preview"] == "# hello"


@pytest.mark.asyncio
async def test_repeated_artifact_uri_is_idempotent():
    artifacts = InMemoryArtifactStore()
    _read_large, write_report, read_artifact = _artifact_tools(artifacts, offload=False)

    first = await write_report({"content": "same report"})
    second = await write_report({"content": "same report"})
    # 内容寻址：相同内容只落一条，URI 不变，不重复创建。
    assert first["artifact_uri"] == second["artifact_uri"]
    assert len(artifacts.list_uris()) == 1

    read_one = await read_artifact({"uri": first["artifact_uri"]})
    read_two = await read_artifact({"uri": first["artifact_uri"]})
    assert read_one == read_two
    assert len(artifacts.list_uris()) == 1


@pytest.mark.asyncio
async def test_invalid_artifact_uri_commits_failed_tool_event_and_recovers():
    provider = ScriptedProvider(
        [
            {"type": "tool_call", "tool": "search_documents", "arguments": {"query": "recovery"}},
            {
                "type": "tool_call",
                "tool": "read_artifact",
                "arguments": {"uri": "doc-a1"},
            },
            {
                "type": "tool_call",
                "tool": "write_report",
                "arguments": {"content": "# report\n- [doc-a1] replay is the plan"},
            },
            {"type": "final_answer", "content": "Briefing written with [doc-a1]."},
        ]
    )
    record = await run_case(provider, case("research-multistep"), "h2-enhanced-v1", "t5")

    # 失败的工具调用必须进 tool_trace（即已提交进事件流），并带结构化错误负载。
    failed = next(c for c in record["tool_trace"] if c["tool"] == "read_artifact")
    body = failed["body"]
    assert body["error"] == "ARTIFACT_URI_INVALID"
    assert body["input_error"]["code"] == "ARTIFACT_URI_INVALID"
    assert body["input_error"]["expected_format"].startswith("mem://")
    assert failed["arguments"] == {"uri": "doc-a1"}

    # 模型拿到错误反馈后自纠：写出报告并完成任务，产物只来自 write_report。
    assert record["status"] == "COMPLETED"
    assert record["artifact_uris"]
