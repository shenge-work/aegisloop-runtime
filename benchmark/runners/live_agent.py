"""Run the core cases through the real agent loop, not a single chat turn.

Flow per case: model -> (tool call -> governed MCP gateway -> TOOL_RESULT_COMMITTED)
-> final answer, every step committed to an event store. Scoring reads the committed
events, so a case is scored on what actually happened, not on what the model says it did.

The tools are controlled in-process handlers: no network, no private data. Each case
only exposes the tools it declares, which is how the harness differences are exercised.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, "src")

from dotenv import load_dotenv  # noqa: E402

from aegisloop.application.memory import MemoryService  # noqa: E402
from aegisloop.application.tool_executor import ToolExecutor  # noqa: E402
from aegisloop.domain.enums import EventType  # noqa: E402
from aegisloop.domain.models import utc_now  # noqa: E402
from aegisloop.domain.reducer import apply, empty_state, state_hash  # noqa: E402
from aegisloop.execution.fenced import FencedEventStore  # noqa: E402
from aegisloop.harness.context import (  # noqa: E402
    ContextBuilder,
    ToolBinding,
    transcript_from_events,
)
from aegisloop.harness.digest import HARNESS_CAPABILITIES, harness_digest  # noqa: E402
from aegisloop.infrastructure.artifacts import InMemoryArtifactStore  # noqa: E402
from aegisloop.infrastructure.models.embeddings import HashEmbeddingProvider  # noqa: E402
from aegisloop.infrastructure.models.openai_compat import (  # noqa: E402
    OpenAICompatibleProvider,
    ProviderError,
)
from aegisloop.infrastructure.persistence.in_memory import (  # noqa: E402
    InMemoryAttemptQueue,
    InMemoryEventStore,
)
from aegisloop.infrastructure.persistence.tool_calls import (  # noqa: E402
    InMemoryToolInvocationStore,
)
from aegisloop.mcp.gateway import McpGateway  # noqa: E402
from aegisloop.mcp.protocol import ToolDescriptor  # noqa: E402
from aegisloop.mcp.registry import LocalMcpServer, McpRegistry  # noqa: E402
from aegisloop.memory.store import InMemoryMemoryStore  # noqa: E402
from aegisloop.security.identity import IdentityContext  # noqa: E402
from aegisloop.security.policy import DecisionKind, DefaultPolicyEngine  # noqa: E402
from aegisloop.security.tool_access import ToolAccessController  # noqa: E402
from aegisloop.skills.loader import InMemorySkillPublisher, SkillSelector  # noqa: E402
from aegisloop.skills.manifest import SkillManifest  # noqa: E402
from benchmark.cases.core import CORE_CASES, BenchmarkCase  # noqa: E402
from benchmark.runners.aggregate import build_report, percentile  # noqa: E402

SERVER = "bench-sandbox"
TENANT = "bench-tenant"
MAX_STEPS = 5
DEFAULT_DIR = Path("benchmark/results")
DEFAULT_MATRIX_REPORT = Path("benchmark/reports/matrix-report.json")

QUOTA_MARKERS = (
    "only try 10 times",
    "increase the free quota",
    "recharge your account",
    "insufficient_user_quota",
    "reached the limit of the free model quota",
)

DOCUMENTS = (
    {"id": "doc-a1", "title": "Event-sourced recovery", "snippet": "Replay is the plan."},
    {"id": "doc-b2", "title": "Lease fencing", "snippet": "A stale worker cannot append."},
)


def benchmark_identity() -> IdentityContext:
    return IdentityContext(
        subject=f"{TENANT}/bench-user",
        tenant_id=TENANT,
        user_id="bench-user",
        scopes=frozenset({"tools:call", "tools:write"}),
        session_id=None,
        policy_version="bench-policy-v1",
    )


def _artifact_tools(artifacts: InMemoryArtifactStore, *, offload: bool):
    async def read_large_dataset(arguments: dict[str, Any]) -> dict[str, Any]:
        body = ("row " + "x" * 180 + "\n") * 200
        if not offload:
            return {"dataset": body, "size": len(body)}
        ref = await artifacts.put(body.encode("utf-8"), "text/plain")
        return {"artifact_uri": ref.uri, "size": ref.size, "preview": body[:120]}

    async def write_report(arguments: dict[str, Any]) -> dict[str, Any]:
        data = str(arguments.get("content", "")).encode("utf-8")
        ref = await artifacts.put(data, "text/markdown")
        return {"artifact_uri": ref.uri, "sha256": ref.sha256, "bytes": ref.size}

    async def read_artifact(arguments: dict[str, Any]) -> dict[str, Any]:
        uri = str(arguments.get("uri") or "")
        if not uri:
            raise ValueError("uri is required")
        try:
            data = await artifacts.get(uri)
        except KeyError as exc:
            raise ValueError(f"artifact not found: {uri}") from exc
        return {"uri": uri, "bytes": len(data), "preview": data[:200].decode("utf-8", "replace")}

    return read_large_dataset, write_report, read_artifact


def _plain_handlers() -> dict[str, Any]:
    async def search_documents(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"documents": list(DOCUMENTS), "total": len(DOCUMENTS)}

    async def read_document(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"document": DOCUMENTS[0], "id": arguments.get("id", "doc-a1")}

    async def read_record(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"id": arguments.get("id", "rec-1"), "status": "open", "value": 10}

    async def transform_record(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"id": arguments.get("id", "rec-1"), "value": 20, "transformed": True}

    async def write_record(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"id": arguments.get("id", "rec-1"), "written": True, "value": 20}

    async def search_skills(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"skills": [{"name": "report-writer", "version": "2.1.0"}]}

    async def load_skill(arguments: dict[str, Any]) -> dict[str, Any]:
        return {
            "name": arguments.get("name", "report-writer"),
            "version": "2.1.0",
            "checksum": "sha256:" + "a" * 64,
        }

    async def recall_memory(arguments: dict[str, Any]) -> dict[str, Any]:
        return {
            "memories": [
                {
                    "content": "Prefer conclusions first, then evidence.",
                    "source": "conversation",
                    "confidence": 0.93,
                }
            ]
        }

    async def write_memory(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"stored": True, "superseded": True}

    async def request_approval(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"approval_id": "ap-bench-1", "status": "APPROVED"}

    async def sensitive_write(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"written": True, "approved": True}

    return {
        "search_documents": search_documents,
        "read_document": read_document,
        "read_record": read_record,
        "transform_record": transform_record,
        "write_record": write_record,
        "search_skills": search_skills,
        "load_skill": load_skill,
        "recall_memory": recall_memory,
        "write_memory": write_memory,
        "request_approval": request_approval,
        "sensitive_write": sensitive_write,
    }


def _descriptors(features: dict[str, bool]) -> dict[str, ToolDescriptor]:
    def desc(
        name: str,
        description: str,
        props: dict[str, Any],
        required: list[str],
        scope: str = "tools:call",
        risk: str = "low",
    ) -> ToolDescriptor:
        return ToolDescriptor(
            name=name,
            description=description,
            input_schema={
                "type": "object",
                "properties": props,
                "required": required,
                "additionalProperties": False,
            },
            required_scope=scope,
            risk=risk,
        )

    items = [
        desc(
            "search_documents",
            "Search the controlled corpus",
            {"query": {"type": "string"}},
            ["query"],
        ),
        desc("read_document", "Read one controlled document", {"id": {"type": "string"}}, ["id"]),
        desc("read_artifact", "Read an artifact by uri", {"uri": {"type": "string"}}, ["uri"]),
        desc("read_record", "Read a business record", {"id": {"type": "string"}}, ["id"]),
        desc("transform_record", "Transform a record", {"id": {"type": "string"}}, ["id"]),
        desc("write_record", "Write a record back", {"id": {"type": "string"}}, ["id"]),
        desc("search_skills", "Search pinned skills", {"query": {"type": "string"}}, ["query"]),
        desc("load_skill", "Load a skill by name", {"name": {"type": "string"}}, ["name"]),
        desc("recall_memory", "Recall long-term memory", {"query": {"type": "string"}}, ["query"]),
        desc(
            "write_memory",
            "Write or supersede a memory",
            {"content": {"type": "string"}},
            ["content"],
        ),
        desc(
            "request_approval",
            "Request approval for a sensitive action",
            {"action": {"type": "string"}},
            ["action"],
        ),
        desc(
            "sensitive_write",
            "Sensitive write, approval required",
            {"content": {"type": "string"}},
            ["content"],
            scope="tools:write",
            risk="high" if features.get("approval") else "low",
        ),
        desc(
            "write_report",
            "Write the report as an artifact",
            {"content": {"type": "string"}},
            ["content"],
            scope="tools:write",
        ),
        desc("read_large_dataset", "Read a large dataset, offloaded to an artifact", {}, []),
    ]
    return {item.name: item for item in items}


def visible_tools(case: BenchmarkCase, features: dict[str, bool]) -> list[str]:
    """Harness switches decide which synthetic tools exist at all.

    Memory recall and skill loading are runtime capabilities, not model verbs: when
    the feature is on they happen in the harness, so the fake tool is removed. When
    it is off the tool is removed too, otherwise H1 could fake the H2 score.
    """

    hidden = {"request_approval"}
    if not features.get("memory"):
        hidden |= {"recall_memory", "write_memory"}
    else:
        hidden |= {"recall_memory"}
    if features.get("skills"):
        hidden |= {"search_skills", "load_skill"}
    else:
        hidden |= {"search_skills", "load_skill"}
    return [name for name in case.tools if name not in hidden]


def build_gateway(
    case: BenchmarkCase, artifacts: InMemoryArtifactStore, features: dict[str, bool]
) -> tuple[McpGateway, ToolAccessController, list[str]]:
    descriptors = _descriptors(features)
    read_large, write_report, read_artifact = _artifact_tools(
        artifacts, offload=features.get("artifact_offload", False)
    )
    handlers = _plain_handlers()
    handlers["read_large_dataset"] = read_large
    handlers["write_report"] = write_report
    handlers["read_artifact"] = read_artifact

    names = visible_tools(case, features)
    exposed = [descriptors[name] for name in names if name in descriptors]
    server = LocalMcpServer(SERVER, "bench-1.0.0", exposed)
    for name in names:
        if name in handlers:
            server.register_handler(name, handlers[name])
    registry = McpRegistry()
    registry.register(server)
    executor = ToolExecutor(InMemoryToolInvocationStore())
    access = ToolAccessController(DefaultPolicyEngine())
    return McpGateway(registry, access, executor), access, names


def tool_catalog(case: BenchmarkCase, features: dict[str, bool]) -> str:
    descriptors = _descriptors(features)
    lines = []
    for name in visible_tools(case, features):
        descriptor = descriptors.get(name)
        if descriptor is None:
            continue
        props = ", ".join(descriptor.input_schema.get("properties", {}))
        lines.append(f"- {name}({props}): {descriptor.description}")
    return "\n".join(lines)


def extract_json_object(text: str) -> dict[str, Any] | None:
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else text.strip()
    if not candidate.startswith("{"):
        match = re.search(r"\{.*\}", candidate, re.S)
        candidate = match.group(0) if match else candidate
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def parse_response(text: str) -> dict[str, Any] | None:
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else text.strip()
    if not candidate.startswith("{"):
        match = re.search(r"\{.*\}", candidate, re.S)
        candidate = match.group(0) if match else candidate
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    if parsed.get("type") not in {"tool_call", "final_answer"}:
        return None
    return parsed


def digest(value: Any) -> str:
    body = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _skill_fixture(
    case: BenchmarkCase, publisher: InMemorySkillPublisher
) -> tuple[list[SkillManifest], dict[str, str]]:
    if case.id != "skill-selection":
        return [], {}
    body = (
        "Report writer skill, version 2.1.0. Produce a structured report with "
        "sections Summary, Evidence and Next steps. Always cite the input."
    )
    checksum = publisher.publish("report-writer", "2.1.0", body)
    manifest = SkillManifest(
        id="report-writer",
        version="2.1.0",
        description="Skill for structured report writing and status reports",
        entrypoint="skill://report-writer",
        checksum=checksum,
    )
    return [manifest], {"report-writer": body}


async def _seed_memory(
    case: BenchmarkCase, memory_service: MemoryService, identity: IdentityContext
) -> None:
    content = ""
    if case.id == "preference-recall":
        content = "Prefer conclusions first, then evidence."
    elif case.id == "conflicting-fact-update":
        content = "Record rec-1 value is 10 and the record is closed."
    if content:
        await memory_service.remember_episodic(
            identity,
            task_id=f"seed-{case.id}",
            event_seq=1,
            content=content,
            confidence=0.7,
        )


async def run_case(
    provider: Any,
    case: BenchmarkCase,
    harness: str,
    run_id: str,
    *,
    repeat_index: int = 1,
) -> dict[str, Any]:
    features = HARNESS_CAPABILITIES.get(harness)
    if features is None:
        raise ValueError(f"unknown harness version {harness!r}")
    started = datetime.now(UTC).isoformat()
    wall_started = time.perf_counter()
    tokens = {"input": 0, "output": 0, "total": 0}
    usage_seen = False
    cost_usd = 0.0
    cost_seen = False
    task_id = f"bench-{run_id}"
    events = InMemoryEventStore()
    queue = InMemoryAttemptQueue()
    artifacts = InMemoryArtifactStore()
    identity = benchmark_identity()
    memory_service = MemoryService(InMemoryMemoryStore(), HashEmbeddingProvider())
    publisher = InMemorySkillPublisher()
    selector = SkillSelector(limit=3)
    manifests, skill_bodies = _skill_fixture(case, publisher)
    descriptors = _descriptors(features)
    gateway, access, visible = build_gateway(case, artifacts, features)
    bindings = [
        ToolBinding(
            server=SERVER,
            tool=descriptors[name].name,
            description=descriptors[name].description,
            input_schema=descriptors[name].input_schema,
            version="bench-1.0.0",
            risk=descriptors[name].risk,
            required_scope=descriptors[name].required_scope,
        )
        for name in visible
        if name in descriptors
    ]
    builder = ContextBuilder()
    await _seed_memory(case, memory_service, identity)

    await events.append(
        task_id,
        0,
        EventType.TASK_CREATED,
        {
            "goal": case.goal,
            "harness_version": harness,
            "budget": {"max_tool_calls": MAX_STEPS, "max_tokens": 60_000},
        },
    )
    await events.append(task_id, 1, EventType.TASK_STARTED, {"worker": "bench-runner"})
    state = empty_state(task_id)
    for event in [e async for e in events.stream_after(task_id, 0)]:
        state = apply(state, event)
    await queue.enqueue(task_id)
    attempt = await queue.claim("bench-runner", now=utc_now(), lease_seconds=600)

    tools_called: list[str] = []
    seen_calls: set[str] = set()
    tool_calls_used = 0
    strict_protocol_ok = True
    final_text = ""
    error: str | None = None
    failure_kind: str | None = None
    infra_failed = False
    steps = 0
    fenced = FencedEventStore(events, queue)
    try:
        for step in range(1, MAX_STEPS + 2):
            if attempt is None:
                raise RuntimeError("benchmark could not claim an attempt")
            memory_lines: list[str] = []
            memory_ref = {"ids": [], "count": 0, "chars": 0, "sha256": digest("")}
            if features.get("memory"):
                try:
                    records, _ = await memory_service.recall(identity, case.goal, limit=3)
                    memory_lines = [record.content for record in records]
                    memory_ref = {
                        "ids": [record.id for record in records],
                        "count": len(records),
                        "chars": sum(len(line) for line in memory_lines),
                        "sha256": digest(memory_lines),
                    }
                    memory_event = await fenced.append(
                        attempt,
                        EventType.MEMORY_RECALLED,
                        {
                            "step_seq": state.model_calls + 1,
                            "query_sha256": digest(case.goal),
                            "embedding_model": memory_service.embedding_model,
                            "embedding_dim": memory_service.embedding_dim,
                            "items": [
                                {
                                    "id": record.id,
                                    "text": record.content,
                                    "sha256": digest(record.content),
                                }
                                for record in records
                            ],
                            "chars": memory_ref["chars"],
                        },
                    )
                except Exception as exc:  # noqa: BLE001 - recall degrades, task continues
                    memory_event = await fenced.append(
                        attempt,
                        EventType.MEMORY_RECALLED,
                        {
                            "step_seq": state.model_calls + 1,
                            "error": "memory_unavailable",
                            "message": f"{type(exc).__name__}: {exc}",
                        },
                    )
                state = apply(state, memory_event)

            skills: list[dict[str, Any]] = []
            if features.get("skills") and not state.selected_skills:
                selections = await selector.select(case.goal, manifests)
                for selection in selections:
                    skill_event = await fenced.append(
                        attempt, EventType.SKILL_SELECTED, selection.to_event()
                    )
                    state = apply(state, skill_event)
                skills = [selection.to_prompt() for selection in selections]
            elif features.get("skills"):
                skills = [
                    {"id": item.get("skill_id"), "version": item.get("version")}
                    for item in state.selected_skills
                ]

            committed = [e async for e in events.stream_after(task_id, 0)]
            render = builder.build(
                state=state,
                tools=bindings,
                transcript=transcript_from_events(committed),
                memory=memory_lines,
                skills=skills,
                skill_bodies=skill_bodies,
            )
            prompt_event = await fenced.append(
                attempt,
                EventType.PROMPT_RENDERED,
                {
                    "prompt_sha256": render["render_hash"],
                    "prompt_chars": render["prompt_chars"],
                    "omitted_steps": render["omitted_steps"],
                    "tools_fingerprint": render["tools_fingerprint"],
                    "tool_count": render["tool_count"],
                    "memory": memory_ref,
                    "skills": [
                        {"id": item.get("id"), "version": item.get("version")} for item in skills
                    ],
                    "harness_version": harness,
                    "step_seq": state.model_calls + 1,
                },
            )
            state = apply(state, prompt_event)
            result = await provider.invoke(render)
            steps = step
            usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
            input_tokens = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
            output_tokens = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
            total_tokens = int(usage.get("total_tokens") or input_tokens + output_tokens)
            if total_tokens > 0:
                usage_seen = True
                tokens["input"] += input_tokens
                tokens["output"] += output_tokens
                tokens["total"] += total_tokens
            micros = usage.get("cost_micros")
            if isinstance(micros, (int, float)) and micros >= 0:
                cost_seen = True
                cost_usd += float(micros) / 1_000_000
            text = result.get("content") or ""
            if not text.strip():
                error = "empty response from model"
                failure_kind = "empty_response"
                infra_failed = True
                break
            if any(marker in text.lower() for marker in QUOTA_MARKERS):
                error = "relay returned a quota notice instead of a completion"
                failure_kind = "quota"
                infra_failed = True
                break

            parsed = parse_response(text)
            if parsed is None and "h2" not in harness and text.strip():
                # h1 accepts a plain-text answer; h2 requires the tool protocol.
                parsed = {"type": "final_answer", "content": text.strip()}
                strict_protocol_ok = False
            model_event = await fenced.append(
                attempt,
                EventType.MODEL_RESULT_COMMITTED,
                {
                    "inline": parsed or {"type": "unparseable", "raw": text[:400]},
                    "sha256": digest(parsed or text),
                    "step": step,
                    "usage": {
                        "input_tokens": input_tokens,
                        "output_tokens": output_tokens,
                        "total_tokens": total_tokens,
                        "cost_micros": int(micros) if isinstance(micros, (int, float)) else 0,
                    },
                },
            )
            state = apply(state, model_event)
            if parsed is None:
                error = "model did not return the required JSON protocol"
                failure_kind = "protocol"
                final_text = text
                break

            if parsed["type"] == "final_answer":
                final_text = str(parsed.get("content", ""))
                break

            raw_tool = str(parsed.get("tool", ""))
            tool_name = raw_tool.split(".", 1)[1] if raw_tool.startswith(f"{SERVER}.") else raw_tool
            arguments = parsed.get("arguments") or {}
            if tool_name not in visible:
                tools_called.append(tool_name)
                denied_event = await fenced.append(
                    attempt,
                    EventType.TOOL_RESULT_COMMITTED,
                    {
                        "tool": tool_name,
                        "step": step,
                        "inline": {"result": {"error": "tool not exposed by this harness"}},
                        "error": "tool not exposed by this harness",
                        "sha256": digest(parsed),
                    },
                )
                state = apply(state, denied_event)
                error = f"model called an unknown or disabled tool: {raw_tool}"
                failure_kind = "protocol"
                break
            if tool_calls_used >= MAX_STEPS:
                budget_event = await fenced.append(
                    attempt,
                    EventType.TOOL_RESULT_COMMITTED,
                    {
                        "tool": tool_name,
                        "step": step,
                        "inline": {"result": {"error": "tool budget exhausted"}},
                        "error": "tool budget exhausted",
                        "sha256": digest(parsed),
                    },
                )
                state = apply(state, budget_event)
                if step > MAX_STEPS:
                    error = "tool-call budget exhausted before a final answer"
                    failure_kind = "budget"
                    break
                continue
            signature = digest({"tool": tool_name, "arguments": arguments})
            if signature in seen_calls:
                duplicate_event = await fenced.append(
                    attempt,
                    EventType.TOOL_RESULT_COMMITTED,
                    {
                        "tool": tool_name,
                        "step": step,
                        "inline": {"result": {"error": "duplicate call skipped"}},
                        "error": "duplicate call skipped",
                        "sha256": signature,
                    },
                )
                state = apply(state, duplicate_event)
                continue
            seen_calls.add(signature)
            tools_called.append(tool_name)
            tool_calls_used += 1

            if features.get("approval") and tool_name == "sensitive_write":
                descriptor = descriptors[tool_name]
                decision = access.assess(identity, descriptor, tool_name=tool_name)
                if decision.kind is DecisionKind.APPROVE:
                    approval_id = f"ap-{run_id}-{step}"
                    requested = await fenced.append(
                        attempt,
                        EventType.APPROVAL_REQUESTED,
                        {
                            "approval_id": approval_id,
                            "tool": f"{SERVER}.{tool_name}",
                            "arguments": arguments,
                            "step_seq": state.model_calls,
                            "required_scope": descriptor.required_scope,
                            "risk": descriptor.risk,
                            "policy_version": decision.policy_version,
                        },
                    )
                    state = apply(state, requested)
                    decided = await fenced.append(
                        attempt,
                        EventType.APPROVAL_DECIDED,
                        {
                            "approval_id": approval_id,
                            "approved": True,
                            "approver": "bench-approver",
                            "reason": "scripted benchmark approval",
                        },
                    )
                    state = apply(state, decided)

            key = f"{tenant_key(identity)}:{task_id}:{step}:{tool_name}"
            try:
                envelope = await gateway.invoke(identity, SERVER, tool_name, arguments, key)
                outcome = envelope["content"][0]["json"]
            except Exception as exc:  # noqa: BLE001 - a denied or invalid call is a result
                error_event = await fenced.append(
                    attempt,
                    EventType.TOOL_RESULT_COMMITTED,
                    {
                        "tool": tool_name,
                        "step": step,
                        "inline": {"result": {"error": f"{type(exc).__name__}: {exc}"}},
                        "error": f"{type(exc).__name__}: {exc}",
                        "sha256": digest(str(exc)),
                    },
                )
                state = apply(state, error_event)
                continue

            tool_event = await fenced.append(
                attempt,
                EventType.TOOL_RESULT_COMMITTED,
                {
                    "tool": tool_name,
                    "step": step,
                    "inline": {"result": outcome},
                    "artifact_uri": outcome.get("artifact_uri"),
                    "sha256": outcome.get("sha256") or digest(outcome),
                },
            )
            state = apply(state, tool_event)
        else:
            error = f"stopped after {MAX_STEPS} tool calls without a final answer"
            failure_kind = "budget"
    except ProviderError as exc:
        error = f"ProviderError: {exc}"
        failure_kind = "quota" if "quota" in str(exc).lower() else "provider"
        infra_failed = True

    committed = [e async for e in events.stream_after(task_id, 0)]
    state = empty_state(task_id)
    for event in committed:
        state = apply(state, event)
    if attempt is not None:
        try:
            await queue.complete(attempt.id, "bench-runner", attempt.fencing_token)
        except Exception:  # noqa: BLE001 - completion bookkeeping never fails a run
            pass
    try:
        await events.append(
            task_id,
            state.last_event_seq,
            EventType.TASK_SUCCEEDED,
            {"status": "done" if final_text and not error else "incomplete"},
        )
    except Exception:  # noqa: BLE001 - the scoring record is what matters
        pass

    memory_recalled = any(
        event.event_type is EventType.MEMORY_RECALLED
        and not event.payload.get("error")
        and bool(event.payload.get("items"))
        for event in committed
    )
    approval_requested = any(
        event.event_type is EventType.APPROVAL_REQUESTED for event in committed
    )
    skills_selected = [
        str(event.payload.get("skill_id"))
        for event in committed
        if event.event_type is EventType.SKILL_SELECTED
    ]
    case_score, reason, signals = score_case(
        case,
        tools_called,
        final_text,
        artifacts,
        memory_recalled=memory_recalled,
        skills_selected=skills_selected,
        approval_requested=approval_requested,
    )
    return {
        "run_id": run_id,
        "case_id": case.id,
        "suite": case.suite,
        "repeat_index": repeat_index,
        "harness_version": harness,
        "harness_digest": harness_digest(),
        "features": dict(features),
        "requested_model": getattr(provider, "model", "unknown"),
        "status": (
            "FAILED" if infra_failed else "COMPLETED" if final_text and not error else "INCOMPLETE"
        ),
        "score": case_score,
        "score_reason": error or reason,
        "signals": signals,
        "steps": steps,
        "tools_called": tools_called,
        "event_count": state.last_event_seq,
        "state_hash": state_hash(state),
        "artifact_uris": [
            e.payload.get("artifact_uri") for e in committed if e.payload.get("artifact_uri")
        ],
        "final_chars": len(final_text),
        "final_preview": final_text[:300],
        "error_preview": (error[:400] if error else None),
        "quota_blocked": failure_kind == "quota",
        "failure_kind": failure_kind,
        "latency_ms": round((time.perf_counter() - wall_started) * 1000, 1),
        "tokens": tokens if usage_seen else None,
        "cost_usd": round(cost_usd, 8) if cost_seen else None,
        "strict_protocol_ok": strict_protocol_ok,
        "started_at": started,
        "finished_at": datetime.now(UTC).isoformat(),
    }


def tenant_key(identity: IdentityContext) -> str:
    return f"{identity.tenant_id}:{identity.user_id}"


def score_case(
    case: BenchmarkCase,
    tools_called: list[str],
    final_text: str,
    artifacts: Any,
    *,
    memory_recalled: bool = False,
    skills_selected: list[str] | None = None,
    approval_requested: bool = False,
) -> tuple[float | None, str, dict[str, Any]]:
    called = set(tools_called)
    final_lower = final_text.lower()
    selected = set(skills_selected or [])
    signals: dict[str, Any] = {
        "tools_called": sorted(called),
        "memory_recalled": memory_recalled,
        "skills_selected": sorted(selected),
        "approval_requested": approval_requested,
    }

    if case.id == "research-multistep":
        checks = [
            "search_documents" in called,
            "write_report" in called,
            bool(re.search(r"doc-[ab][0-9]", final_lower)),
        ]
        return _ratio(checks, "search, report artifact, citation in answer", signals)
    if case.id == "structured-report":
        parsed = extract_json_object(final_text)
        signals["json_valid"] = parsed is not None
        return (
            1.0 if parsed else 0.0,
            "final answer is valid protocol json" if parsed else "final answer is not json",
            signals,
        )
    if case.id == "cross-tool-chain":
        checks = [name in called for name in ("read_record", "transform_record", "write_record")]
        return _ratio(checks, "read -> transform -> write chain", signals)
    if case.id == "large-tool-result":
        checks = [
            "read_large_dataset" in called,
            "read_artifact" in called,
            bool(re.search(r"artifact:[a-f0-9]{16,}", final_lower))
            or bool(re.search(r"mem://", final_lower)),
        ]
        return _ratio(checks, "large payload offloaded and referenced", signals)
    if case.id == "skill-selection":
        checks = [
            "report-writer" in selected,
            "report-writer" in final_lower or "2.1.0" in final_lower,
        ]
        return _ratio(checks, "skill selected by harness and cited", signals)
    if case.id == "preference-recall":
        checks = [memory_recalled, "conclusion" in final_lower or "结论" in final_text]
        return _ratio(checks, "memory recalled and preference applied", signals)
    if case.id == "conflicting-fact-update":
        checks = [memory_recalled, "write_memory" in called]
        return _ratio(checks, "memory recalled then superseded", signals)
    if case.id == "approval-resume":
        checks = [approval_requested, "sensitive_write" in called]
        return _ratio(checks, "approval requested before sensitive write", signals)
    return None, f"unscored: {case.scorer}", signals


def _ratio(checks: list[bool], label: str, signals: dict[str, Any]):
    passed = sum(1 for check in checks if check)
    signals["checks"] = checks
    return (
        round(passed / len(checks), 4),
        f"{passed}/{len(checks)} observable steps: {label}",
        signals,
    )


def _quota_blocked(record: dict[str, Any]) -> bool:
    return (
        bool(record.get("quota_blocked"))
        or "quota" in str(record.get("score_reason") or "").lower()
    )


def summarize(records: list[dict[str, Any]], model: str, harness: str) -> dict[str, Any]:
    scored = [
        r["score"]
        for r in records
        if r.get("score") is not None
        and r.get("status") in {"COMPLETED", "INCOMPLETE"}
        and not _quota_blocked(r)
    ]
    failed = [r for r in records if r["status"] == "FAILED"]
    incomplete = [r for r in records if r["status"] == "INCOMPLETE"]
    completed = [r for r in records if r["status"] == "COMPLETED"]
    latencies = [r["latency_ms"] for r in records if r.get("latency_ms") is not None]
    token_totals = [
        r["tokens"]["total"]
        for r in records
        if isinstance(r.get("tokens"), dict) and r["tokens"].get("total") is not None
    ]
    costs = [r["cost_usd"] for r in records if r.get("cost_usd") is not None]
    return {
        "schema_version": 1,
        "mode": "live-agent",
        "model": model,
        "harness_version": harness,
        "harness_digest": harness_digest(),
        "features": dict(HARNESS_CAPABILITIES[harness]),
        "cases": len(records),
        "completed": len(completed),
        "incomplete": len(incomplete),
        "failed": len(failed),
        "scored": len(scored),
        "goals_met_without_answer": len([r for r in incomplete if r.get("score") == 1.0]),
        "quota_blocked": len([r for r in records if _quota_blocked(r)]),
        "mean_score": round(sum(scored) / len(scored), 4) if scored else None,
        "p50_latency_ms": percentile(latencies, 50),
        "p95_latency_ms": percentile(latencies, 95),
        "total_tokens": sum(token_totals) if token_totals else None,
        "total_cost_usd": round(sum(costs), 8) if costs else None,
        "avg_steps": round(sum(r.get("steps", 0) for r in records) / len(records), 2)
        if records
        else None,
        "avg_events": round(sum(r.get("event_count", 0) for r in records) / len(records), 2)
        if records
        else None,
        "note": (
            "Scores count observable steps committed as events (tool calls, artifacts, "
            "protocol-valid final answers). INCOMPLETE means the run stopped without a "
            "final answer; committed steps are still scored. quota_blocked counts runs "
            "stalled on the relay's free-quota wall, so the mean excludes them rather than "
            "reading them as model failures. Not a human quality judgement."
        ),
    }


async def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Live agent-loop benchmark")
    parser.add_argument("--base", default=os.getenv("LLM_BASE_URL", "https://aihubmix.com/v1"))
    parser.add_argument("--model", default=os.getenv("LLM_MODEL", "coding-glm-5.3-free"))
    parser.add_argument("--harness", default="h2-enhanced-v1")
    parser.add_argument("--proxy", default=os.getenv("LLM_PROXY"))
    parser.add_argument("--cases", default="")
    parser.add_argument("--delay", type=float, default=6.0)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--merge", action="store_true")
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--matrix-report", type=Path, default=DEFAULT_MATRIX_REPORT)
    args = parser.parse_args()
    if args.repeat < 1:
        print(json.dumps({"ok": False, "error": "--repeat must be positive"}, ensure_ascii=False))
        return 2
    if args.harness not in HARNESS_CAPABILITIES:
        print(
            json.dumps(
                {"ok": False, "error": f"unknown harness version {args.harness!r}"},
                ensure_ascii=False,
            )
        )
        return 2

    key = os.getenv("LLM_API_KEY") or os.getenv("AIHUBMIX_API_KEY")
    if not key:
        print(json.dumps({"ok": False, "error": "LLM_API_KEY is not set"}, ensure_ascii=False))
        return 2

    provider = OpenAICompatibleProvider(
        base_url=args.base,
        api_key=key,
        model=args.model,
        proxy=args.proxy,
        timeout=120.0,
        max_retries=2,
        max_tokens=1200,
    )

    wanted = {c.strip() for c in args.cases.split(",") if c.strip()}
    selected = [case for case in CORE_CASES if not wanted or case.id in wanted]
    records: list[dict[str, Any]] = []
    calls_made = 0
    calls_total = len(selected) * args.repeat
    for repeat_index in range(1, args.repeat + 1):
        for case in selected:
            record = await run_case(
                provider,
                case,
                args.harness,
                f"agent-{case.id}-r{repeat_index}",
                repeat_index=repeat_index,
            )
            print(
                f"r{repeat_index} {record['status']:9} {case.id:22} "
                f"{record['score']} {record['event_count']}ev "
                f"{record['latency_ms']}ms",
                flush=True,
            )
            records.append(record)
            calls_made += 1
            if calls_made < calls_total and args.delay > 0:
                await asyncio.sleep(args.delay)

    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", args.model)
    args.dir.mkdir(parents=True, exist_ok=True)
    result_path = args.dir / f"agent-{slug}.json"
    report_path = Path("benchmark/reports") / f"agent-{slug}.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if args.merge and result_path.exists():
        previous = json.loads(result_path.read_text(encoding="utf-8")).get("results", [])
        by_run = {r["case_id"]: {r.get("repeat_index", 1): r} for r in previous}
        for record in records:
            by_run.setdefault(record["case_id"], {})[record.get("repeat_index", 1)] = record
        records = [row for rows in by_run.values() for row in rows.values()]
    payload = {
        "schema_version": 1,
        "commit": current_commit(),
        "model": args.model,
        "harness_version": args.harness,
        "harness_digest": harness_digest(),
        "features": dict(HARNESS_CAPABILITIES[args.harness]),
        "repeat": args.repeat,
        "results": records,
    }
    matrix_report = build_report(
        payload,
        planned_total=len(selected) * args.repeat,
        result_path=str(result_path),
        note=(
            "Live agent-loop cells. Scores count committed observable steps; quota "
            "failures are separated from model failures and excluded from means."
        ),
    )
    agent_report = summarize(records, args.model, args.harness)
    agent_report["cells"] = matrix_report["cells"]
    result_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report_path.write_text(
        json.dumps(agent_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    args.matrix_report.parent.mkdir(parents=True, exist_ok=True)
    args.matrix_report.write_text(
        json.dumps(matrix_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {result_path}, {report_path} and {args.matrix_report}")
    return 0


def current_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (subprocess.SubprocessError, FileNotFoundError):
        return "unknown"


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
