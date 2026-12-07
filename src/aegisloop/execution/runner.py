"""Server-side task runner: the plan → act → observe harness.

One attempt, one lease, one committed step at a time. The model proposes exactly one
command per step; the runtime records it, dispatches only authorized tools through
the governed gateway, and records the observation before asking again.

A committed model result *is* the command record. If a worker dies after the tool ran
but before the result was committed, replay re-issues the same idempotency key, so
the tool layer returns the cached outcome instead of repeating the side effect.
"""

import asyncio
import hashlib
import json
import logging
from contextlib import nullcontext
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.application.approvals import ApprovalService
from aegisloop.application.memory import MemoryService
from aegisloop.application.metering import MeteringService
from aegisloop.application.ports import (
    ArtifactStore,
    AttemptStore,
    EventStore,
    ModelProvider,
)
from aegisloop.domain.approval import ApprovalRejected
from aegisloop.domain.budget import ensure_model_budget, ensure_tool_budget
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.errors import (
    BudgetExhausted,
    DomainError,
    Forbidden,
    ReconcileRequired,
    ResourceNotFound,
    ToolInputError,
)
from aegisloop.domain.metering import MeterEvent, MeterUnit
from aegisloop.domain.models import Attempt, TaskEvent, utc_now
from aegisloop.domain.redaction import redact_text, set_redacted_attribute
from aegisloop.domain.reducer import TaskState, apply, empty_state
from aegisloop.domain.usage import normalize_usage
from aegisloop.execution.fenced import FencedEventStore
from aegisloop.harness.context import (
    ContextBuilder,
    ToolBinding,
    TranscriptItem,
    transcript_from_events,
)
from aegisloop.harness.dispatcher import ToolDispatcher
from aegisloop.harness.planner import CONTINUE, FINAL, INVALID, TOOL, Command, Planner
from aegisloop.infrastructure.persistence.kernel import PostgresMeterStore
from aegisloop.infrastructure.persistence.postgres import (
    PostgresAttemptQueue,
    PostgresEventStore,
)
from aegisloop.infrastructure.persistence.projection import PostgresTaskProjector
from aegisloop.memory.store import MemoryUnavailable
from aegisloop.observability.telemetry import Telemetry, timed
from aegisloop.security.kernel import KernelContext
from aegisloop.security.policy import DecisionKind
from aegisloop.skills.loader import (
    SkillIntegrityError,
    SkillLoader,
    SkillPublisher,
    SkillRoutingError,
    SkillSelector,
)
from aegisloop.skills.manifest import SkillManifest

TERMINAL = {TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELED}
logger = logging.getLogger(__name__)


class TaskRunner:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession] | None,
        model: ModelProvider,
        *,
        max_steps: int = 12,
        metering: MeteringService | None = None,
        dispatcher: ToolDispatcher | None = None,
        approvals: ApprovalService | None = None,
        context: ContextBuilder | None = None,
        planner: Planner | None = None,
        telemetry: Telemetry | None = None,
        model_gate: asyncio.Semaphore | None = None,
        tool_gate: asyncio.Semaphore | None = None,
        skill_selector: SkillSelector | None = None,
        skill_manifests: list[SkillManifest] | None = None,
        skill_publisher: SkillPublisher | None = None,
        memory: MemoryService | None = None,
        memory_limit: int = 3,
        memory_context_max_chars: int = 2000,
        registered_harness_versions: list[str] | None = None,
        artifacts: ArtifactStore | None = None,
        prompt_render_mode: str = "artifact",
        prompt_inline_limit: int = 4096,
        event_store: EventStore | None = None,
        attempt_queue: AttemptStore | None = None,
        step_timeout_seconds: float = 300.0,
    ) -> None:
        if event_store is not None and attempt_queue is None:
            raise ValueError("an in-memory event store needs an attempt queue")
        self._sessions = sessionmaker
        self._events = event_store
        self._attempts = attempt_queue
        self._metered_events: list[MeterEvent] = []
        self._model = model
        self._max_steps = max_steps
        self._metering = metering
        self._dispatcher = dispatcher
        self._approvals = approvals
        self._context = context or ContextBuilder()
        self._planner = planner or Planner()
        self._telemetry = telemetry or Telemetry()
        self._model_gate = model_gate
        self._tool_gate = tool_gate
        self._skill_selector = skill_selector
        self._skill_manifests = tuple(skill_manifests or ())
        self._skill_publisher = skill_publisher
        self._memory = memory
        self._memory_limit = max(1, memory_limit)
        self._memory_context_max_chars = max(1, memory_context_max_chars)
        self._registered_harness_versions = (
            frozenset(registered_harness_versions)
            if registered_harness_versions is not None
            else None
        )
        self._artifacts = artifacts
        self._prompt_render_mode = prompt_render_mode
        self._prompt_inline_limit = prompt_inline_limit
        if step_timeout_seconds <= 0:
            raise ValueError("step_timeout_seconds must be positive")
        self._step_timeout_seconds = step_timeout_seconds

    async def _load(self, task_id: str) -> tuple[TaskState, list[TaskEvent]]:
        if self._events is not None:
            events = [event async for event in self._events.stream_after(task_id, 0)]
        else:
            assert self._sessions is not None
            async with self._sessions() as session:
                events = [
                    event async for event in PostgresEventStore(session).stream_after(task_id, 0)
                ]
        state = empty_state(task_id)
        for event in events:
            state = apply(state, event)
        return state, events

    async def _commit(
        self,
        attempt: Attempt,
        event_type: EventType,
        payload: dict[str, Any],
        meter_events: tuple[MeterEvent, ...] = (),
    ) -> Any:
        if self._events is not None:
            assert self._attempts is not None
            event = await FencedEventStore(self._events, self._attempts).append(
                attempt,
                event_type,
                payload,
                now=utc_now(),
            )
            self._metered_events.extend(meter_events)
            self._telemetry.record_event(event_type.value)
            return event

        assert self._sessions is not None
        async with self._sessions() as session, session.begin():
            fenced = FencedEventStore(
                PostgresEventStore(session), PostgresAttemptQueue(self._sessions, session=session)
            )
            event = await fenced.append(
                attempt,
                event_type,
                payload,
                now=utc_now(),
                projector=PostgresTaskProjector(session),
            )
            # Same transaction as the event: a rollback removes both facts.
            if meter_events:
                await PostgresMeterStore(session).record(list(meter_events))
            self._telemetry.record_event(event_type.value)
            return event

    async def _fail(
        self, attempt: Attempt, code: str, message: str, details: dict[str, Any] | None = None
    ) -> None:
        failure = {"code": code, "message": message}
        if details:
            failure.update(details)
        await self._commit(attempt, EventType.TASK_FAILED, {"failure": failure})

    async def _select_skills(self, attempt: Attempt, state: TaskState) -> TaskState:
        """Select once per task; a committed event makes replay idempotent."""

        if self._skill_selector is None or state.selected_skills:
            return state
        selections = await self._skill_selector.select(state.goal, self._skill_manifests)
        for selection in selections:
            event = await self._commit(attempt, EventType.SKILL_SELECTED, selection.to_event())
            state = apply(state, event)
        return state

    async def _load_selected_skills(self, state: TaskState) -> dict[str, str]:
        if self._skill_publisher is None:
            return {}
        loader = SkillLoader(self._skill_publisher)
        bodies: dict[str, str] = {}
        for item in state.selected_skills:
            skill_id = str(item.get("skill_id") or "")
            version = str(item.get("version") or "")
            manifest = next(
                (
                    candidate
                    for candidate in self._skill_manifests
                    if candidate.id == skill_id and candidate.version == version
                ),
                None,
            )
            if manifest is None:
                continue
            loaded = await loader.load(manifest)
            bodies[skill_id] = loaded.instructions
        return bodies

    def _request(
        self,
        state: TaskState,
        transcript: list[TranscriptItem],
        identity: KernelContext,
        skill_bodies: dict[str, str] | None = None,
        memory: list[str] | None = None,
    ) -> dict[str, Any]:
        tools: list[ToolBinding] = (
            self._dispatcher.bindings_for(identity) if self._dispatcher else []
        )
        skills = [
            {
                "id": item.get("skill_id"),
                "version": item.get("version"),
                "description": item.get("description", ""),
                "checksum": item.get("checksum", ""),
            }
            for item in state.selected_skills
        ]
        note = "本回合无匹配 skill" if self._skill_selector is not None and not skills else None
        return self._context.build(
            state=state,
            tools=tools,
            transcript=transcript,
            memory=memory,
            skills=skills,
            skill_note=note,
            skill_bodies=skill_bodies,
        )

    async def _recall_memory(
        self, attempt: Attempt, state: TaskState, identity: KernelContext
    ) -> tuple[list[str], dict[str, Any] | None, TaskState]:
        """Recall before every model call and pin the exact bytes in an event.

        Replay must not re-query the store: the same event prefix has to rebuild
        the same prompt. The event keeps the injected lines, their ids and a hash.
        """

        if self._memory is None:
            return [], None, state
        step_seq = state.model_calls + 1
        try:
            records, _vector = await self._memory.recall(
                identity, state.goal, limit=self._memory_limit
            )
        except MemoryUnavailable as exc:
            event = await self._commit(
                attempt,
                EventType.MEMORY_RECALLED,
                {
                    "step_seq": step_seq,
                    "items": [],
                    "chars": 0,
                    "embedding_model": self._memory.embedding_model,
                    "embedding_dim": self._memory.embedding_dim,
                    "error": "memory_unavailable",
                    "message": str(exc)[:200],
                },
            )
            state = apply(state, event)
            return (
                [],
                {
                    "ids": [],
                    "count": 0,
                    "chars": 0,
                    "sha256": _memory_digest([]),
                    "error": "memory_unavailable",
                },
                state,
            )

        items: list[dict[str, Any]] = []
        lines: list[str] = []
        used = 0
        for record in records:
            text, _redactions = redact_text(record.content.replace("\n", " ").strip())
            if not text:
                continue
            line = f"- {text}"
            if items and used + len(line) + 1 > self._memory_context_max_chars:
                break
            if len(line) > self._memory_context_max_chars:
                line = line[: self._memory_context_max_chars - 1] + "…"
            items.append(
                {
                    "id": record.id,
                    "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    "content": text,
                }
            )
            lines.append(line)
            used += len(line) + 1

        block_chars = len("[memory]\n" + "\n".join(lines)) if lines else 0
        event = await self._commit(
            attempt,
            EventType.MEMORY_RECALLED,
            {
                "step_seq": step_seq,
                "query_sha256": hashlib.sha256(state.goal.encode("utf-8")).hexdigest(),
                "embedding_model": self._memory.embedding_model,
                "embedding_dim": self._memory.embedding_dim,
                "items": items,
                "chars": block_chars,
            },
        )
        return (
            lines,
            {
                "ids": [item["id"] for item in items],
                "count": len(items),
                "chars": block_chars,
                "sha256": _memory_digest(items),
            },
            apply(state, event),
        )

    def _model_meter(self, state: TaskState, usage: dict[str, int]) -> tuple[MeterEvent, ...]:
        if self._metering is None or not state.tenant_id:
            return ()
        return tuple(
            self._metering.model_usage(
                state.tenant_id,
                task_id=state.task_id,
                usage=usage,
                step_seq=state.model_calls + 1,
                trace_id=state.trace_id,
            )
        )

    def _tool_meter(self, state: TaskState, tool_name: str) -> tuple[MeterEvent, ...]:
        if not state.tenant_id:
            return ()
        return (
            MeterEvent(
                tenant_id=state.tenant_id,
                task_id=state.task_id,
                unit=MeterUnit.TOOL_CALL,
                quantity=1,
                source=f"tool:{tool_name}",
                trace_id=state.trace_id,
                step_seq=state.model_calls,
            ),
        )

    async def _render_prompt(
        self,
        request: dict[str, Any],
        state: TaskState,
        memory_ref: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body = {
            "prompt_sha256": request["render_hash"],
            "prompt_chars": request["prompt_chars"],
            "omitted_steps": request["omitted_steps"],
            "tools_fingerprint": request["tools_fingerprint"],
            "tool_count": request["tool_count"],
            "memory": memory_ref or {"ids": [], "count": 0, "chars": 0},
            "skills": [
                {
                    "id": item.get("skill_id"),
                    "version": item.get("version"),
                    "checksum": item.get("checksum", ""),
                }
                for item in state.selected_skills
            ],
            "harness_version": state.harness_version,
            "model": type(self._model).__name__.lower(),
            "step_seq": state.model_calls + 1,
        }
        messages = request["messages"]
        canonical = json.dumps(messages, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if self._prompt_render_mode == "hash":
            body["prompt_body"] = {"mode": "hash"}
            return body
        if self._artifacts is not None:
            ref = await self._artifacts.put(canonical.encode("utf-8"), "application/json")
            body["prompt_body"] = {"artifact_uri": ref.uri}
            return body
        if self._prompt_render_mode == "inline" and len(canonical) <= self._prompt_inline_limit:
            body["prompt_body"] = {"inline": messages}
        else:
            # No artifact store is configured (unit/soak runners): keep the bytes
            # inline rather than dropping the only copy of the attempted input.
            body["prompt_body"] = {"mode": "inline", "inline": messages}
        return body

    async def handle(self, attempt: Attempt) -> None:
        with self._telemetry.task_span(attempt):
            await self._handle(attempt)

    async def _handle(self, attempt: Attempt) -> None:
        state, events = await self._load(attempt.task_id)
        if state.status in TERMINAL:
            return
        if (
            self._registered_harness_versions is not None
            and state.harness_version not in self._registered_harness_versions
        ):
            await self._fail(
                attempt,
                "HARNESS_VERSION_MISMATCH",
                f"harness version {state.harness_version!r} is not registered",
                {
                    "pinned": state.harness_version,
                    "registered": sorted(self._registered_harness_versions),
                },
            )
            return
        transcript = transcript_from_events(events)
        if state.status is TaskStatus.CANCELING:
            await self._commit(attempt, EventType.TASK_CANCELED, {"reason": "cancel requested"})
            return
        if state.status is TaskStatus.WAITING_APPROVAL:
            # Nothing to do until a decision arrives and a fresh attempt is enqueued.
            return

        if state.status is TaskStatus.PENDING:
            event = await self._commit(
                attempt, EventType.TASK_STARTED, {"worker_id": attempt.lease_owner}
            )
            state = apply(state, event)

        try:
            state = await self._select_skills(attempt, state)
        except SkillRoutingError as exc:
            await self._fail(attempt, "SKILL_NOT_FOUND", str(exc))
            return
        try:
            skill_bodies = await self._load_selected_skills(state)
        except SkillIntegrityError as exc:
            await self._fail(attempt, "SKILL_INTEGRITY", str(exc))
            return
        for _ in range(self._max_steps):
            if state.approved_action:
                await self._run_approved(attempt, state, _identity_for(state), transcript)
                state = await self._refresh_state(attempt.task_id)
                if state.status in TERMINAL or state.status is TaskStatus.WAITING_APPROVAL:
                    return
                continue
            if state.status is TaskStatus.CANCELING:
                await self._commit(attempt, EventType.TASK_CANCELED, {"reason": "cancel requested"})
                return

            try:
                ensure_model_budget(state)
            except BudgetExhausted as exc:
                await self._fail(attempt, exc.code, str(exc))
                return

            identity = _identity_for(state)
            memory_lines, memory_ref, state = await self._recall_memory(attempt, state, identity)
            request = self._request(state, transcript, identity, skill_bodies, memory_lines)
            started = timed()
            step_seq = state.model_calls + 1
            with self._telemetry.step_span(state, step_seq, "decide") as step_span:
                render = await self._render_prompt(request, state, memory_ref)
                render_event = await self._commit(attempt, EventType.PROMPT_RENDERED, render)
                state = apply(state, render_event)
                try:
                    async with self._model_gate or nullcontext():
                        async with asyncio.timeout(self._step_timeout_seconds):
                            result = await self._model.invoke(request)
                except TimeoutError:
                    # The provider gets its own socket budget first; this is the
                    # outer deadline that stops a wedged call holding a worker.
                    await self._fail(
                        attempt,
                        "STEP_TIMEOUT",
                        f"model call exceeded {self._step_timeout_seconds:g}s at step {step_seq}",
                        {"step_seq": step_seq, "timeout_seconds": self._step_timeout_seconds},
                    )
                    return
                usage = normalize_usage(result.get("usage"))
                payload = _inline(result)
                payload["usage"] = usage
                event = await self._commit(
                    attempt,
                    EventType.MODEL_RESULT_COMMITTED,
                    payload,
                    self._model_meter(state, usage),
                )
                state = apply(state, event)
                transcript.append(_model_item(event))
                command = self._planner.parse(result)
                set_redacted_attribute(step_span, "aegisloop.command", command.kind)

            latency_ms = (timed() - started) * 1000
            self._telemetry.record_model(
                provider=type(self._model).__name__.lower(),
                usage=usage,
                latency_ms=latency_ms,
            )
            self._telemetry.record_step(latency_ms=latency_ms, action=command.kind)
            if command.kind == CONTINUE:
                continue
            if command.kind == FINAL:
                success = await self._commit(
                    attempt,
                    EventType.TASK_SUCCEEDED,
                    {
                        "model_calls": state.model_calls,
                        "tool_calls": state.tool_calls,
                        "trace_id": state.trace_id,
                    },
                )
                await self._write_episodic(state, success.event_seq, command.content)
                return
            if command.kind == INVALID:
                await self._fail(attempt, "UNKNOWN_ACTION", command.error)
                return
            if command.kind == TOOL:
                paused = await self._run_tool(attempt, state, command, transcript, identity)
                state = await self._refresh_state(attempt.task_id)
                if paused or state.status in TERMINAL:
                    return
                continue

        await self._fail(
            attempt,
            "STEP_LIMIT_REACHED",
            f"task did not finish within {self._max_steps} steps",
        )

    async def _write_episodic(self, state: TaskState, event_seq: int, answer: str) -> None:
        """Derive one memory from the committed outcome; best effort, never fatal.

        The source event makes the write replayable and idempotent: re-running the
        same task returns the existing record instead of duplicating it.
        """

        if self._memory is None:
            return
        body = state.goal if not answer.strip() else f"{state.goal}\n{answer.strip()}"
        try:
            await self._memory.remember_episodic(
                _identity_for(state),
                task_id=state.task_id,
                event_seq=event_seq,
                content=body,
                confidence=0.6,
            )
        except Exception:  # memory is derived data; a failure must not rewrite task state
            logger.exception("episodic memory write failed for task %s", state.task_id)

    async def _run_tool(
        self,
        attempt: Attempt,
        state: TaskState,
        command: Command,
        transcript: list[TranscriptItem],
        identity: KernelContext,
    ) -> bool:
        """Dispatch one tool call; return True when the step is parked for approval."""

        if self._dispatcher is None:
            await self._fail(
                attempt,
                "TOOL_NOT_AVAILABLE",
                "no tool registry is configured for this worker",
            )
            return False
        try:
            ensure_tool_budget(state)
        except BudgetExhausted as exc:
            await self._fail(attempt, exc.code, str(exc))
            return False

        try:
            binding, decision = self._dispatcher.assess_for(identity, command.tool)
        except ResourceNotFound as exc:
            await self._commit(
                attempt,
                EventType.TOOL_RESULT_COMMITTED,
                {
                    "tool": command.tool,
                    "inline": {"result": {"error": str(exc)}},
                    "error": str(exc),
                },
            )
            await self._fail(attempt, "TOOL_NOT_AVAILABLE", str(exc))
            return False

        if decision.kind is DecisionKind.DENY:
            await self._fail(attempt, "TOOL_FORBIDDEN", decision.reason)
            return False
        if decision.kind is DecisionKind.APPROVE:
            await self._request_approval(attempt, state, identity, binding, command, decision)
            return True

        await self._execute_tool(
            attempt,
            state,
            identity,
            binding,
            command.arguments,
            step_seq=state.model_calls,
            transcript=transcript,
        )
        return False

    def _record_tool(self, tool: str, outcome: str, started: float) -> None:
        self._telemetry.record_tool(
            tool=tool, outcome=outcome, latency_ms=(timed() - started) * 1000
        )

    async def _request_approval(
        self,
        attempt: Attempt,
        state: TaskState,
        identity: KernelContext,
        binding: ToolBinding,
        command: Command,
        decision,
    ) -> None:
        if self._approvals is None:
            await self._fail(attempt, "APPROVAL_UNAVAILABLE", "no approval service is configured")
            return
        required_scope = binding.required_scope or "tools:call"
        action = f"tool:{binding.name}"
        approval = await self._approvals.request_for_task(
            identity,
            task_id=state.task_id,
            tenant_id=state.tenant_id,
            user_id=state.user_id,
            action=action,
            required_scope=required_scope,
            trace_id=state.trace_id,
            policy_version=decision.policy_version,
        )
        await self._commit(
            attempt,
            EventType.APPROVAL_REQUESTED,
            {
                "approval_id": approval.id,
                "tool": binding.name,
                "arguments": command.arguments,
                "step_seq": state.model_calls,
                "required_scope": required_scope,
                "risk": decision.risk.value,
                "policy_version": decision.policy_version,
            },
        )

    async def _run_approved(
        self,
        attempt: Attempt,
        state: TaskState,
        identity: KernelContext,
        transcript: list[TranscriptItem],
    ) -> None:
        action = state.approved_action or {}
        if self._dispatcher is None or self._approvals is None:
            await self._fail(attempt, "APPROVAL_UNAVAILABLE", "approval cannot be executed")
            return
        tool = str(action.get("tool") or "")
        approval_id = str(action.get("approval_id") or "")
        required_scope = str(action.get("required_scope") or "tools:call")
        binding = self._dispatcher.resolve_for(identity, tool)
        if binding is None:
            await self._fail(attempt, "TOOL_NOT_AVAILABLE", f"tool {tool} is not available")
            return
        try:
            await self._approvals.consume(
                identity,
                approval_id,
                action=f"tool:{tool}",
                required_scope=required_scope,
                trace_id=state.trace_id,
            )
        except (ApprovalRejected, ResourceNotFound) as exc:
            await self._fail(attempt, "APPROVAL_INVALID", str(exc))
            return
        arguments = action.get("arguments")
        await self._execute_tool(
            attempt,
            state,
            identity,
            binding,
            arguments if isinstance(arguments, dict) else {},
            step_seq=int(action.get("step_seq") or state.model_calls),
            transcript=transcript,
        )

    async def _execute_tool(
        self,
        attempt: Attempt,
        state: TaskState,
        identity: KernelContext,
        binding: ToolBinding,
        arguments: dict[str, Any],
        *,
        step_seq: int,
        transcript: list[TranscriptItem],
    ) -> None:
        started = timed()
        try:
            async with self._tool_gate or nullcontext():
                async with asyncio.timeout(self._step_timeout_seconds):
                    dispatched = await self._dispatcher.dispatch(  # type: ignore[union-attr]
                        identity,
                        task_id=state.task_id,
                        step_seq=step_seq,
                        name=binding.name,
                        arguments=arguments,
                    )
        except TimeoutError:
            # Cancelling a tool coroutine cannot prove the remote side did not
            # run. Never invent a result: park the task for reconciliation.
            self._record_tool(binding.name, "timeout", started)
            await self._fail(
                attempt,
                "RECONCILE_REQUIRED",
                f"tool {binding.name} exceeded {self._step_timeout_seconds:g}s; outcome unknown",
                {"tool": binding.name, "timeout_seconds": self._step_timeout_seconds},
            )
            return
        except Forbidden as exc:
            self._record_tool(binding.name, "forbidden", started)
            await self._fail(attempt, "TOOL_FORBIDDEN", str(exc))
            return
        except ResourceNotFound as exc:
            self._record_tool(binding.name, "unavailable", started)
            await self._fail(attempt, "TOOL_NOT_AVAILABLE", str(exc))
            return
        except ReconcileRequired as exc:
            self._record_tool(binding.name, "reconcile", started)
            await self._fail(attempt, "RECONCILE_REQUIRED", f"tool outcome unknown: {exc}")
            return
        except ToolInputError as exc:
            # A bad argument the model can correct: commit it as a failed tool
            # result the next step can read, instead of failing the whole task.
            self._record_tool(binding.name, "invalid", started)
            result = {
                "error": exc.code,
                "message": str(exc),
                "input_error": exc.to_payload(),
            }
            payload = _inline(
                {
                    "tool": binding.name,
                    "arguments": arguments,
                    "result": result,
                }
            )
            payload["tool"] = binding.name
            payload["error"] = exc.code
            event = await self._commit(
                attempt,
                EventType.TOOL_RESULT_COMMITTED,
                payload,
            )
            transcript.append(_tool_item(event))
            return
        except DomainError as exc:
            self._record_tool(binding.name, "failed", started)
            await self._fail(attempt, "TOOL_INVOCATION_FAILED", str(exc))
            return
        self._record_tool(dispatched.tool.name, "ok", started)

        payload = _inline(
            {
                "tool": dispatched.tool.name,
                "arguments": arguments,
                "result": dispatched.result,
                "idempotency_key": dispatched.idempotency_key,
            }
        )
        payload["tool"] = dispatched.tool.name
        event = await self._commit(
            attempt,
            EventType.TOOL_RESULT_COMMITTED,
            payload,
            self._tool_meter(state, dispatched.tool.name),
        )
        transcript.append(_tool_item(event))

    async def _refresh_state(self, task_id: str) -> TaskState:
        state, _events = await self._load(task_id)
        return state


def _identity_for(state: TaskState) -> KernelContext:
    """Execute with the scopes admitted at task creation, not with worker ambient rights."""

    return KernelContext(
        subject="worker:task",
        tenant_id=state.tenant_id,
        user_id=state.user_id,
        scopes=frozenset(state.scopes),
        session_id=None,
        policy_version="runtime",
        trace_id=state.trace_id,
    )


def _memory_digest(items: list[dict[str, Any]]) -> str:
    canonical = json.dumps(
        [{"id": item["id"], "sha256": item["sha256"]} for item in items],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _model_item(event: TaskEvent) -> TranscriptItem:
    payload = event.payload
    inline = payload.get("inline")
    text = ""
    if isinstance(inline, dict):
        text = str(inline.get("content") or inline.get("text") or "")
        if not text:
            text = json.dumps(inline, ensure_ascii=False, sort_keys=True)
    return TranscriptItem(kind="model", text=text, seq=event.event_seq)


def _tool_item(event: TaskEvent) -> TranscriptItem:
    payload = event.payload
    inline = payload.get("inline")
    body = inline.get("result") if isinstance(inline, dict) else None
    text = json.dumps(body, ensure_ascii=False, sort_keys=True) if body is not None else ""
    return TranscriptItem(
        kind="tool",
        text=text,
        name=str(payload.get("tool") or ""),
        seq=event.event_seq,
    )


def _inline(result: dict[str, Any]) -> dict[str, Any]:
    body = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {"inline": result, "sha256": hashlib.sha256(body.encode("utf-8")).hexdigest()}
