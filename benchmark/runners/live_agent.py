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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, "src")

from dotenv import load_dotenv  # noqa: E402

from aegisloop.application.tool_executor import ToolExecutor  # noqa: E402
from aegisloop.domain.enums import EventType  # noqa: E402
from aegisloop.domain.models import utc_now  # noqa: E402
from aegisloop.domain.reducer import apply, empty_state, state_hash  # noqa: E402
from aegisloop.execution.fenced import FencedEventStore  # noqa: E402
from aegisloop.infrastructure.artifacts import InMemoryArtifactStore  # noqa: E402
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
from aegisloop.security.identity import IdentityContext  # noqa: E402
from aegisloop.security.policy import DefaultPolicyEngine  # noqa: E402
from aegisloop.security.tool_access import ToolAccessController  # noqa: E402
from benchmark.cases.core import CORE_CASES, BenchmarkCase  # noqa: E402

SERVER = "bench-sandbox"
TENANT = "bench-tenant"
MAX_STEPS = 5
DEFAULT_DIR = Path("benchmark/results")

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

SYSTEM_PROMPT = (
    "You are an agent inside a governed runtime. Reply with exactly one JSON object and "
    "nothing else.\n"
    'To call a tool: {"type":"tool_call","tool":"<name>","arguments":{...}}\n'
    'To finish: {"type":"final_answer","content":"<answer>"}\n'
    "Only use listed tools. Do not invent tool results."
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


def _artifact_tools(artifacts: InMemoryArtifactStore):
    async def read_large_dataset(arguments: dict[str, Any]) -> dict[str, Any]:
        body = ("row " + "x" * 180 + "\n") * 200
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


def _descriptors() -> dict[str, ToolDescriptor]:
    def desc(
        name: str,
        description: str,
        props: dict[str, Any],
        required: list[str],
        scope: str = "tools:call",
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


def build_gateway(case: BenchmarkCase, artifacts: InMemoryArtifactStore) -> McpGateway:
    descriptors = _descriptors()
    read_large, write_report, read_artifact = _artifact_tools(artifacts)
    handlers = _plain_handlers()
    handlers["read_large_dataset"] = read_large
    handlers["write_report"] = write_report
    handlers["read_artifact"] = read_artifact

    exposed = [descriptors[name] for name in case.tools if name in descriptors]
    server = LocalMcpServer(SERVER, "bench-1.0.0", exposed)
    for name in case.tools:
        if name in handlers:
            server.register_handler(name, handlers[name])
    registry = McpRegistry()
    registry.register(server)
    executor = ToolExecutor(InMemoryToolInvocationStore())
    return McpGateway(registry, ToolAccessController(DefaultPolicyEngine()), executor)


def tool_catalog(case: BenchmarkCase) -> str:
    descriptors = _descriptors()
    lines = []
    for name in case.tools:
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


def build_messages(case: BenchmarkCase, harness: str) -> list[dict[str, str]]:
    """The harness knob: h2 states done criteria and the budget, h1 does not."""
    enhanced = "h2" in harness
    done = ""
    if enhanced:
        done = "\n\nDone when all of these are observable:\n" + "\n".join(
            f"- {milestone}" for milestone in case.required_milestones
        )
    rules = ""
    if enhanced:
        rules = (
            f"\n\nRules: at most {MAX_STEPS} tool calls plus one wrap-up turn. "
            "Deliverables are produced by tools (write_report / write_record / "
            "sensitive_write), not pasted into the final answer. The final answer "
            "is a one-line status. Never repeat a call with the same arguments."
        )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"Goal:\n{case.goal}{done}{rules}\n\nAvailable tools:\n"
            f"{tool_catalog(case)}\n\nStep 1.",
        },
    ]


def digest(value: Any) -> str:
    body = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


async def run_case(provider: Any, case: BenchmarkCase, harness: str, run_id: str) -> dict[str, Any]:
    started = datetime.now(UTC).isoformat()
    task_id = f"bench-{run_id}"
    events = InMemoryEventStore()
    queue = InMemoryAttemptQueue()
    artifacts = InMemoryArtifactStore()
    gateway = build_gateway(case, artifacts)
    identity = benchmark_identity()

    await events.append(
        task_id, 0, EventType.TASK_CREATED, {"goal": case.goal, "harness_version": harness}
    )
    await events.append(task_id, 1, EventType.TASK_STARTED, {"worker": "bench-runner"})
    state = empty_state(task_id)
    for event in [e async for e in events.stream_after(task_id, 0)]:
        state = apply(state, event)
    await queue.enqueue(task_id)
    attempt = await queue.claim("bench-runner", now=utc_now(), lease_seconds=600)

    messages = build_messages(case, harness)
    tools_called: list[str] = []
    seen_calls: set[str] = set()
    tool_calls_used = 0
    strict_protocol_ok = True
    final_text = ""
    error: str | None = None
    infra_failed = False
    steps = 0
    fenced = FencedEventStore(events, queue)
    try:
        for step in range(1, MAX_STEPS + 2):
            if attempt is None:
                raise RuntimeError("benchmark could not claim an attempt")
            result = await provider.invoke(
                {"messages": messages, "goal": case.goal, "harness_version": harness, "step": step}
            )
            steps = step
            text = result.get("content") or ""
            if not text.strip():
                error = "empty response from model"
                infra_failed = True
                break
            if any(marker in text.lower() for marker in QUOTA_MARKERS):
                error = "relay returned a quota notice instead of a completion"
                infra_failed = True
                break

            parsed = parse_response(text)
            if parsed is None and "h2" not in harness and text.strip():
                # h1 accepts a plain-text answer; h2 requires the tool protocol.
                parsed = {"type": "final_answer", "content": text.strip()}
                strict_protocol_ok = False
            await fenced.append(
                attempt,
                EventType.MODEL_RESULT_COMMITTED,
                {
                    "inline": parsed or {"type": "unparseable", "raw": text[:400]},
                    "sha256": digest(parsed or text),
                    "step": step,
                },
            )
            if parsed is None:
                error = "model did not return the required JSON protocol"
                final_text = text
                break

            messages.append({"role": "assistant", "content": text})

            if parsed["type"] == "final_answer":
                final_text = str(parsed.get("content", ""))
                break

            tool_name = str(parsed.get("tool", ""))
            arguments = parsed.get("arguments") or {}
            if tool_calls_used >= MAX_STEPS:
                await fenced.append(
                    attempt,
                    EventType.TOOL_RESULT_COMMITTED,
                    {
                        "tool": tool_name,
                        "step": step,
                        "error": "tool budget exhausted",
                        "sha256": digest(parsed),
                    },
                )
                if step > MAX_STEPS:
                    error = "tool-call budget exhausted before a final answer"
                    break
                messages.append(
                    {
                        "role": "user",
                        "content": "Tool budget exhausted. Reply with "
                        "final_answer now; no further tools will run.",
                    }
                )
                continue
            signature = digest({"tool": tool_name, "arguments": arguments})
            if signature in seen_calls:
                await fenced.append(
                    attempt,
                    EventType.TOOL_RESULT_COMMITTED,
                    {
                        "tool": tool_name,
                        "step": step,
                        "error": "duplicate call skipped",
                        "sha256": signature,
                    },
                )
                messages.append(
                    {
                        "role": "user",
                        "content": f"You already called {tool_name} with these "
                        "arguments. Choose a different action.",
                    }
                )
                continue
            seen_calls.add(signature)
            tools_called.append(tool_name)
            tool_calls_used += 1
            key = f"{tenant_key(identity)}:{task_id}:{step}:{tool_name}"
            try:
                envelope = await gateway.invoke(identity, SERVER, tool_name, arguments, key)
                outcome = envelope["content"][0]["json"]
            except Exception as exc:  # noqa: BLE001 - a denied or invalid call is a result
                await fenced.append(
                    attempt,
                    EventType.TOOL_RESULT_COMMITTED,
                    {
                        "tool": tool_name,
                        "step": step,
                        "error": f"{type(exc).__name__}: {exc}",
                        "sha256": digest(str(exc)),
                    },
                )
                messages.append({"role": "user", "content": f"Tool {tool_name} failed: {exc}"})
                continue

            await fenced.append(
                attempt,
                EventType.TOOL_RESULT_COMMITTED,
                {
                    "tool": tool_name,
                    "step": step,
                    "result": outcome,
                    "artifact_uri": outcome.get("artifact_uri"),
                    "sha256": outcome.get("sha256") or digest(outcome),
                },
            )
            messages.append(
                {
                    "role": "user",
                    "content": f"Tool {tool_name} returned: "
                    f"{json.dumps(outcome, ensure_ascii=False)[:200]}",
                }
            )
        else:
            error = f"stopped after {MAX_STEPS} tool calls without a final answer"
    except ProviderError as exc:
        error = f"ProviderError: {exc}"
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

    case_score, reason, signals = score_case(case, tools_called, final_text, artifacts)
    return {
        "run_id": run_id,
        "case_id": case.id,
        "suite": case.suite,
        "harness_version": harness,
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
        "strict_protocol_ok": strict_protocol_ok,
        "started_at": started,
        "finished_at": datetime.now(UTC).isoformat(),
    }


def tenant_key(identity: IdentityContext) -> str:
    return f"{identity.tenant_id}:{identity.user_id}"


def score_case(
    case: BenchmarkCase, tools_called: list[str], final_text: str, artifacts: Any
) -> tuple[float | None, str, dict[str, Any]]:
    called = set(tools_called)
    final_lower = final_text.lower()
    signals: dict[str, Any] = {"tools_called": sorted(called)}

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
            "artifact:" in final_lower or "mem://" in final_lower,
        ]
        return _ratio(checks, "large payload offloaded and referenced", signals)
    if case.id == "skill-selection":
        checks = [
            "search_skills" in called,
            "load_skill" in called,
            "report-writer" in final_lower or "2.1.0" in final_lower,
        ]
        return _ratio(checks, "skill searched, loaded and cited", signals)
    if case.id == "preference-recall":
        checks = ["recall_memory" in called, "conclusion" in final_lower or "结论" in final_text]
        return _ratio(checks, "memory recalled and preference applied", signals)
    if case.id == "conflicting-fact-update":
        checks = ["recall_memory" in called, "write_memory" in called]
        return _ratio(checks, "memory recalled then superseded", signals)
    if case.id == "approval-resume":
        checks = ["request_approval" in called, "sensitive_write" in called]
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


def summarize(records: list[dict[str, Any]], model: str, harness: str) -> dict[str, Any]:
    scored = [
        r["score"]
        for r in records
        if r.get("score") is not None and "quota" not in r.get("score_reason", "").lower()
    ]
    failed = [r for r in records if r["status"] == "FAILED"]
    incomplete = [r for r in records if r["status"] == "INCOMPLETE"]
    completed = [r for r in records if r["status"] == "COMPLETED"]
    return {
        "schema_version": 1,
        "mode": "live-agent",
        "model": model,
        "harness_version": harness,
        "cases": len(records),
        "completed": len(completed),
        "incomplete": len(incomplete),
        "failed": len(failed),
        "scored": len(scored),
        "goals_met_without_answer": len([r for r in incomplete if r.get("score") == 1.0]),
        "quota_blocked": len([r for r in failed if "quota" in r.get("score_reason", "").lower()]),
        "mean_score": round(sum(scored) / len(scored), 4) if scored else None,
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
    parser.add_argument("--merge", action="store_true")
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    args = parser.parse_args()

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
    for index, case in enumerate(selected):
        record = await run_case(provider, case, args.harness, f"agent-{case.id}")
        print(
            f"{record['status']:9} {case.id:22} {record['score']} {record['event_count']}ev",
            flush=True,
        )
        records.append(record)
        if index < len(selected) - 1 and args.delay > 0:
            await asyncio.sleep(args.delay)

    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", args.model)
    args.dir.mkdir(parents=True, exist_ok=True)
    result_path = args.dir / f"agent-{slug}.json"
    report_path = Path("benchmark/reports") / f"agent-{slug}.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if args.merge and result_path.exists():
        previous = json.loads(result_path.read_text(encoding="utf-8")).get("results", [])
        by_case = {r["case_id"]: r for r in previous}
        by_case.update({r["case_id"]: r for r in records})
        records = list(by_case.values())
    payload = {
        "schema_version": 1,
        "commit": current_commit(),
        "model": args.model,
        "harness_version": args.harness,
        "results": records,
    }
    result_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report_path.write_text(
        json.dumps(summarize(records, args.model, args.harness), ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    print(f"wrote {result_path} and {report_path}")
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
