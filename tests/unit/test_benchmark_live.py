import json

import pytest

from benchmark.cases.core import CORE_CASES
from benchmark.runners.aggregate import aggregate_cells, build_report
from benchmark.runners.live_agent import run_case, summarize


class _ScriptedProvider:
    model = "scripted-model"

    def __init__(self, script: list[dict]):
        self.script = list(script)

    async def invoke(self, request: dict) -> dict:
        item = self.script.pop(0)
        return {
            "content": json.dumps(item),
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }


@pytest.mark.asyncio
async def test_live_run_records_usage_and_repeat_cells() -> None:
    case = next(c for c in CORE_CASES if c.id == "research-multistep")
    records = []
    for repeat in (1, 2):
        provider = _ScriptedProvider(
            [
                {
                    "type": "tool_call",
                    "tool": "search_documents",
                    "arguments": {"query": "events"},
                },
                {"type": "final_answer", "content": "doc-a1 supports replay."},
            ]
        )
        record = await run_case(
            provider, case, "h1-basic-v1", f"agent-{case.id}-r{repeat}", repeat_index=repeat
        )
        assert record["status"] == "COMPLETED"
        assert record["repeat_index"] == repeat
        assert record["latency_ms"] >= 0
        assert record["tokens"] == {"input": 20, "output": 10, "total": 30}
        assert record["cost_usd"] is None
        records.append(record)

    cells = aggregate_cells(records)
    assert cells[0]["n"] == 2
    assert cells[0]["mean_score"] == records[0]["score"]

    summary = summarize(records, "scripted-model", "h1-basic-v1")
    assert summary["cases"] == 2
    assert summary["total_tokens"] == 60
    assert summary["total_cost_usd"] is None

    payload = {"commit": "abc", "results": records}
    report = build_report(payload, planned_total=2, result_path="results/x.json")
    assert report["runs_total"] == 2
    assert report["cells"][0]["n"] == 2


class _AdaptiveArtifactProvider:
    """Reads the artifact URI out of the prompt, like a real model would."""

    model = "scripted-model"

    def __init__(self) -> None:
        self.step = 0
        self.uri = "none"

    async def invoke(self, request: dict) -> dict:
        import re

        self.step += 1
        text = "\n".join(message["content"] for message in request["messages"])
        match = re.search(r"mem://[a-f0-9]{16,}", text)
        if match:
            self.uri = match.group(0)
        if self.step == 1:
            item = {
                "type": "tool_call",
                "tool": "bench-sandbox.read_large_dataset",
                "arguments": {},
            }
        elif self.step == 2:
            item = {
                "type": "tool_call",
                "tool": "read_artifact",
                "arguments": {"uri": self.uri},
            }
        else:
            item = {"type": "final_answer", "content": f"Stored {self.uri}"}
        return {"content": json.dumps(item), "usage": {"total_tokens": 10}}


@pytest.mark.asyncio
async def test_h1_and_h2_differ_by_events_not_by_prompt_text() -> None:
    case = next(c for c in CORE_CASES if c.id == "preference-recall")
    script = [
        {
            "type": "tool_call",
            "tool": "write_report",
            "arguments": {"content": "Conclusion: apply the preference. Evidence: seeded memory."},
        },
        {"type": "final_answer", "content": "Conclusion written."},
    ]
    h1 = await run_case(_ScriptedProvider(script), case, "h1-basic-v1", "pref-h1")
    h2 = await run_case(_ScriptedProvider(script), case, "h2-enhanced-v1", "pref-h2")
    assert h2["score"] == 1.0
    assert h1["score"] < h2["score"]
    assert h2["signals"]["memory_recalled"] is True
    assert h1["signals"]["memory_recalled"] is False


@pytest.mark.asyncio
async def test_h2_selects_skill_in_harness_without_skill_tools() -> None:
    case = next(c for c in CORE_CASES if c.id == "skill-selection")
    record = await run_case(
        _ScriptedProvider([{"type": "final_answer", "content": "Used report-writer 2.1.0."}]),
        case,
        "h2-enhanced-v1",
        "skill-h2",
    )
    assert record["score"] == 1.0
    assert record["signals"]["skills_selected"] == ["report-writer"]
    assert "search_skills" not in record["tools_called"]


@pytest.mark.asyncio
async def test_h2_conflicting_fact_commits_memory_at_terminal() -> None:
    case = next(c for c in CORE_CASES if c.id == "conflicting-fact-update")
    record = await run_case(
        _ScriptedProvider(
            [
                {
                    "type": "tool_call",
                    "tool": "write_memory",
                    "arguments": {"content": "Record rec-1 value is 20 and the record is open."},
                },
                {"type": "final_answer", "content": "Updated: rec-1 is 20 and open."},
            ]
        ),
        case,
        "h2-enhanced-v1",
        "conflict-h2",
    )
    assert record["status"] == "COMPLETED"
    assert record["score"] == 1.0
    assert record["signals"]["memory_written"] is True
    assert len(record["memory_write_ids"]) == 1
    assert record["memory_supersedes"]
    assert record["memory_write_mode"] == "terminal_proposal"


@pytest.mark.asyncio
async def test_h2_memory_proposal_is_discarded_when_task_fails() -> None:
    case = next(c for c in CORE_CASES if c.id == "conflicting-fact-update")
    record = await run_case(
        _ScriptedProvider(
            [
                {
                    "type": "tool_call",
                    "tool": "write_memory",
                    "arguments": {"content": "Record rec-1 value is 20."},
                },
                {
                    "type": "tool_call",
                    "tool": "missing_tool",
                    "arguments": {},
                },
            ]
        ),
        case,
        "h2-enhanced-v1",
        "conflict-fail",
    )
    assert record["memory_write_ids"] == []
    assert record["signals"]["memory_written"] is False


@pytest.mark.asyncio
async def test_h2_approval_halts_then_resumes_the_sensitive_write() -> None:
    case = next(c for c in CORE_CASES if c.id == "approval-resume")
    record = await run_case(
        _ScriptedProvider(
            [
                {
                    "type": "tool_call",
                    "tool": "sensitive_write",
                    "arguments": {"content": "quarterly close approved"},
                },
                {"type": "final_answer", "content": "done"},
            ]
        ),
        case,
        "h2-enhanced-v1",
        "approval-h2",
    )
    assert record["score"] == 1.0
    assert record["signals"]["approval_requested"] is True
    assert record["signals"]["approval_verified"] is True
    assert record["signals"]["tool_executed_once"] is True
    assert record["tools_called"] == ["sensitive_write"]


@pytest.mark.asyncio
async def test_h2_offloads_large_payload_and_h1_cannot_reference_it() -> None:
    case = next(c for c in CORE_CASES if c.id == "large-tool-result")
    h2 = await run_case(_AdaptiveArtifactProvider(), case, "h2-enhanced-v1", "large-h2")
    h1 = await run_case(_AdaptiveArtifactProvider(), case, "h1-basic-v1", "large-h1")
    assert h2["score"] == 1.0
    assert h1["score"] < h2["score"]


class _CachedProvider:
    model = "scripted-model"

    async def invoke(self, request: dict) -> dict:
        return {
            "content": json.dumps({"type": "final_answer", "content": "Conclusion: done."}),
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "total_tokens": 120,
                "prompt_tokens_details": {"cached_tokens": 40},
                "cost_micros": 250,
            },
        }


@pytest.mark.asyncio
async def test_live_run_reports_cache_and_context_metrics() -> None:
    case = next(c for c in CORE_CASES if c.id == "preference-recall")
    record = await run_case(_CachedProvider(), case, "h2-enhanced-v1", "metrics-h2")
    assert record["cache_hit_rate"] == 0.4
    assert record["cached_input_tokens"] == 40
    assert record["prompt_chars"] > 0
    assert record["context_window_chars"] > record["prompt_chars"]
    assert 0 < record["context_occupancy"] < 1
    assert record["cost_usd"] == 0.00025

    summary = summarize([record], "scripted-model", "h2-enhanced-v1")
    assert summary["cache_hit_rate"] == 0.4
    assert summary["context_occupancy"] == record["context_occupancy"]
    assert summary["probe"]["run_id"] == "metrics-h2"


class _PricedProvider:
    model = "priced-model"
    input_rate = 0.155
    output_rate = 0.62

    async def invoke(self, request: dict) -> dict:
        return {
            "content": json.dumps({"type": "final_answer", "content": "Conclusion: done."}),
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "total_tokens": 120,
                "cost_micros": 123,
            },
        }


@pytest.mark.asyncio
async def test_live_run_records_the_rates_behind_its_cost() -> None:
    case = next(c for c in CORE_CASES if c.id == "preference-recall")
    record = await run_case(_PricedProvider(), case, "h2-enhanced-v1", "priced-h2")

    assert record["cost_usd"] == 0.000123
    assert record["pricing"] == {
        "input_usd_per_million": 0.155,
        "output_usd_per_million": 0.62,
    }


@pytest.mark.asyncio
async def test_live_constraint_case_needs_no_tools() -> None:
    case = next(c for c in CORE_CASES if c.id == "constraint-scheduling")
    provider = _ScriptedProvider(
        [
            {
                "type": "final_answer",
                "content": '{"makespan": 7, "critical_path": ["A", "C"]}',
            }
        ]
    )
    record = await run_case(provider, case, "h1-basic-v1", "constraint-h1")
    assert record["status"] == "COMPLETED"
    assert record["score"] == 1.0
    assert record["tools_called"] == []


@pytest.mark.asyncio
async def test_live_conflicting_evidence_reads_the_newest_document() -> None:
    case = next(c for c in CORE_CASES if c.id == "conflicting-evidence")
    provider = _ScriptedProvider(
        [
            {
                "type": "tool_call",
                "tool": "search_documents",
                "arguments": {"query": "recovery target"},
            },
            {"type": "tool_call", "tool": "read_document", "arguments": {"id": "doc-c3"}},
            {
                "type": "tool_call",
                "tool": "write_report",
                "arguments": {"content": "Current target is 15 minutes, per doc-c3."},
            },
            {"type": "final_answer", "content": "doc-c3: 15 minutes"},
        ]
    )
    record = await run_case(provider, case, "h1-basic-v1", "conflict-h1")
    assert record["status"] == "COMPLETED"
    assert record["score"] == 1.0
    assert record["tools_called"] == ["search_documents", "read_document", "write_report"]
