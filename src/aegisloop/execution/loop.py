"""Agent loop: one deterministic step at a time, every step committed before the next.

The model proposes; the control plane records. If the process dies after the model
returns but before the event commits, replay simply re-asks the model for that step.
"""

import hashlib
import json
from datetime import datetime
from typing import Any

from aegisloop.application.ports import ArtifactStore, CheckpointStore, ModelProvider
from aegisloop.application.replay import save_checkpoint
from aegisloop.domain.enums import EventType
from aegisloop.domain.models import Attempt, utc_now
from aegisloop.domain.reducer import TaskState, apply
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
    ) -> None:
        self._fenced = fenced
        self._model = model
        self._artifacts = artifacts
        self._inline_limit = inline_limit
        self._checkpoints = checkpoints
        self._checkpoint_every = checkpoint_every

    async def step(
        self, attempt: Attempt, state: TaskState, now: datetime | None = None
    ) -> TaskState:
        result = await self._model.invoke(
            {
                "task_id": state.task_id,
                "goal": state.goal,
                "harness_version": state.harness_version,
                "step": state.model_calls + 1,
                "last_event_seq": state.last_event_seq,
            }
        )
        payload = await self._materialize(result)
        event = await self._fenced.append(
            attempt, EventType.MODEL_RESULT_COMMITTED, payload, now=now or utc_now()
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
