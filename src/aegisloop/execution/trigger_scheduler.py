"""TriggerScheduler: one tick turns due schedules into ordinary tasks.

Idempotency is carried by the task's client_request_id (`trigger:<id>:<due>`), so
two schedulers racing over the same due slot still create only one task. The
schedule is advanced with a compare-and-set, so a slower worker cannot rewind it.
"""

import logging
from datetime import datetime

from aegisloop.application.tasks import TaskService
from aegisloop.domain.models import utc_now
from aegisloop.domain.trigger import TriggerKind
from aegisloop.infrastructure.persistence.triggers import (
    InMemoryTriggerStore,
    PostgresTriggerStore,
)
from aegisloop.security.identity import IdentityContext

logger = logging.getLogger(__name__)


class TriggerScheduler:
    def __init__(
        self,
        store: PostgresTriggerStore | InMemoryTriggerStore,
        tasks: TaskService,
        *,
        max_per_tick: int = 50,
    ) -> None:
        self._store = store
        self._tasks = tasks
        self._max = max_per_tick

    async def tick(self, now: datetime | None = None) -> int:
        now = now or utc_now()
        fired = 0
        for trigger in await self._store.due(now, limit=self._max):
            identity = IdentityContext(
                subject=f"trigger:{trigger.id}",
                tenant_id=trigger.tenant_id,
                user_id=trigger.user_id,
                scopes=frozenset(trigger.scopes),
                session_id=None,
                policy_version="trigger",
                roles=frozenset({"operator"}),
            )
            try:
                await self._tasks.create_task(
                    identity,
                    goal=trigger.goal,
                    client_request_id=f"trigger:{trigger.id}:{trigger.next_run_at.isoformat()}",
                    harness_version=trigger.harness_version,
                    model_config=trigger.model_config,
                    budget=trigger.budget,
                )
            except Exception:
                # A quota rejection must not stall the schedule; record and move on.
                logger.exception("trigger %s could not create a task", trigger.id)
            advanced = await self._store.advance(trigger, expected=trigger.next_run_at)
            if advanced:
                fired += 1
            if trigger.kind is TriggerKind.ONCE and advanced:
                logger.info("one-shot trigger %s disabled", trigger.id)
        return fired


__all__ = ["TriggerScheduler"]
