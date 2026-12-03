"""Trigger endpoints: durable schedules are tenant-owned and scope-gated."""

from typing import Annotated

from fastapi import APIRouter, Depends

from aegisloop.api.dependencies import get_identity, get_trigger_service
from aegisloop.api.schemas import TriggerCreateRequest, TriggerResponse
from aegisloop.application.triggers import TriggerService
from aegisloop.domain.errors import Forbidden
from aegisloop.security.identity import IdentityContext

router = APIRouter(tags=["triggers"])

READ_SCOPE = "triggers:read"
WRITE_SCOPE = "triggers:write"


def _require(identity: IdentityContext, scope: str) -> None:
    if scope not in identity.scopes:
        raise Forbidden(f"scope {scope} is required")


@router.post("/v1/triggers", response_model=TriggerResponse)
async def create_trigger(
    body: TriggerCreateRequest,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    triggers: Annotated[TriggerService, Depends(get_trigger_service)],
) -> TriggerResponse:
    _require(identity, WRITE_SCOPE)
    trigger = await triggers.create(
        identity,
        goal=body.goal,
        kind=body.kind,
        interval_seconds=body.interval_seconds,
        start_at=body.start_at,
        harness_version=body.harness_version,
        model_config=body.model,
        budget=body.budget,
    )
    return TriggerResponse.from_domain(trigger)


@router.get("/v1/triggers", response_model=list[TriggerResponse])
async def list_triggers(
    identity: Annotated[IdentityContext, Depends(get_identity)],
    triggers: Annotated[TriggerService, Depends(get_trigger_service)],
) -> list[TriggerResponse]:
    _require(identity, READ_SCOPE)
    return [TriggerResponse.from_domain(item) for item in await triggers.list(identity)]


@router.delete("/v1/triggers/{trigger_id}", status_code=204)
async def delete_trigger(
    trigger_id: str,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    triggers: Annotated[TriggerService, Depends(get_trigger_service)],
) -> None:
    _require(identity, WRITE_SCOPE)
    await triggers.delete(identity, trigger_id)
