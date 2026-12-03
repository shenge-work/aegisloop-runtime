"""Agent loop: one deterministic step at a time, every step committed before the next.

The model proposes; the control plane records. If the process dies after the model
returns but before the event commits, replay simply re-asks the model for that step.
"""

import asyncio
import hashlib
import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

from aegisloop.application.ports import ArtifactStore, CheckpointStore, ModelProvider, TaskProjector
from aegisloop.application.replay import save_checkpoint
from aegisloop.domain.budget import ensure_model_budget
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.errors import BudgetExhausted, StepTimeout, TaskCancelled
from aegisloop.domain.models import Attempt, utc_now
from aegisloop.domain.reducer import TaskState, apply
from aegisloop.domain.usage import normalize_usage
from aegisloop.execution.fenced import FencedEventStore

DEFAULT_INLINE_LIMIT = 4096


class AgentLoop:
    def __init__(
        self,
        fenced: FencedEventStore,
        model: ModelProvider,
        artifacts: ArtifactStore,
        *,
        inline_limit: int = DEFAULT_INLINE_LIMIT,
        checkpoints: CheckpointStore | None = None,
        checkpoint_every: int = 0,
        step_timeout: float | None = None,
        guard: Callable[[], None] | None = None,
        projector: TaskProjector | None = None,
    ) -> None:
        self._fenced = fenced
        self._model = model
        self._artifacts = artifacts
        self._inline_limit = inline_limit
        self._checkpoints = checkpoints
        self._checkpoint_every = checkpoint_every
        self._step_timeout = step_timeout
        self._guard = guard
        self._projector = projector

    async def step(
        self, attempt: Attempt, state: TaskState, now: datetime | None = None
    ) -> TaskState:
        if state.status is TaskStatus.CANCELING:
            raise TaskCancelled(f"task {state.task_id} was canceled before the next step")
        if self._guard is not None:
            self._guard()
        try:
            ensure_model_budget(state)
        except BudgetExhausted as exc:
            await self._fenced.append(
                attempt,
                EventType.TASK_FAILED,
                {
                    "failure": {"code": exc.code, "message": str(exc)},
                    "budget": state.budget,
                },
                now=now or utc_now(),
                projector=self._projector,
            )
            raise

        request = {
            "task_id": state.task_id,
            "goal": state.goal,
            "harness_version": state.harness_version,
            "step": state.model_calls + 1,
            "last_event_seq": state.last_event_seq,
        }
        if self._step_timeout is None:
            result = await self._model.invoke(request)
        else:
            try:
                async with asyncio.timeout(self._step_timeout):
                    result = await self._model.invoke(request)
            except TimeoutError as exc:
                raise StepTimeout(f"model step exceeded {self._step_timeout:g}s") from exc

        payload = await self._materialize(result)
        payload["usage"] = normalize_usage(result.get("usage"))
        event = await self._fenced.append(
            attempt,
            EventType.MODEL_RESULT_COMMITTED,
            payload,
            now=now or utc_now(),
            projector=self._projector,
        )
        new_state = apply(state, event)
        if (
            self._checkpoints is not None
            and self._checkpoint_every > 0
            and new_state.model_calls % self._checkpoint_every == 0
        ):
            await save_checkpoint(self._checkpoints, new_state)
        return new_state

    async def _materialize(self, result: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        if len(body) <= self._inline_limit:
            return {"inline": result, "sha256": digest}

        ref = await self._artifacts.put(body.encode("utf-8"), "application/json")
        return {
            "artifact_uri": ref.uri,
            "sha256": ref.sha256,
            "size": ref.size,
            "media_type": ref.media_type,
            "summary": body[:200],
        }
