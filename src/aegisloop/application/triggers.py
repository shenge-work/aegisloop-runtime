"""TriggerService: tenant-owned schedules that materialise as normal tasks."""

from collections.abc import Callable
from datetime import datetime

from aegisloop.domain.errors import InvalidTransition, ResourceNotFound
from aegisloop.domain.models import utc_now
from aegisloop.domain.trigger import Trigger, TriggerKind
from aegisloop.infrastructure.persistence.triggers import (
    InMemoryTriggerStore,
    PostgresTriggerStore,
)
from aegisloop.security.identity import IdentityContext

DEFAULT_BUDGET = {"max_tokens": 60_000, "max_tool_calls": 20}
MIN_INTERVAL_SECONDS = 5


class TriggerService:
    def __init__(
        self,
        store: PostgresTriggerStore | InMemoryTriggerStore,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._store = store
        self._clock = clock

    async def create(
        self,
        identity: IdentityContext,
        *,
        goal: str,
        kind: str,
        interval_seconds: int,
        start_at: datetime | None = None,
        harness_version: str = "h1-basic-v1",
        model_config: dict | None = None,
        budget: dict | None = None,
    ) -> Trigger:
        if not goal.strip():
            raise InvalidTransition("a trigger needs a goal")
        try:
            trigger_kind = TriggerKind(kind)
        except ValueError as exc:
            raise InvalidTransition(f"unknown trigger kind {kind!r}") from exc
        if interval_seconds < MIN_INTERVAL_SECONDS:
            raise InvalidTransition(f"interval must be at least {MIN_INTERVAL_SECONDS}s")

        trigger = Trigger(
            tenant_id=identity.tenant_id,
            user_id=identity.user_id,
            goal=goal,
            scopes=tuple(sorted(identity.scopes)),
            kind=trigger_kind,
            interval_seconds=interval_seconds,
            next_run_at=start_at or self._clock(),
            harness_version=harness_version,
            model_config=dict(model_config or {"provider": "fake"}),
            budget=dict(budget or DEFAULT_BUDGET),
        )
        return await self._store.add(trigger)

    async def list(self, identity: IdentityContext) -> list[Trigger]:
        return [
            trigger
            for trigger in await self._store.list_for_tenant(identity.tenant_id)
            if trigger.user_id == identity.user_id
        ]

    async def get(self, identity: IdentityContext, trigger_id: str) -> Trigger:
        trigger = await self._store.get(trigger_id)
        if (
            trigger is None
            or trigger.tenant_id != identity.tenant_id
            or trigger.user_id != identity.user_id
        ):
            raise ResourceNotFound("trigger")
        return trigger

    async def delete(self, identity: IdentityContext, trigger_id: str) -> None:
        await self.get(identity, trigger_id)
        await self._store.delete(identity.tenant_id, trigger_id)


__all__ = ["DEFAULT_BUDGET", "MIN_INTERVAL_SECONDS", "TriggerService"]
