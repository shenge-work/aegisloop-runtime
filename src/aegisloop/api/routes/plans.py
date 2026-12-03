"""Plan-level approval endpoints: propose, inspect, approve or reject."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from aegisloop.api.dependencies import get_identity, get_plan_service
from aegisloop.api.schemas import PlanCreateRequest, PlanDecisionRequest, PlanResponse
from aegisloop.application.plans import PlanService
from aegisloop.security.identity import IdentityContext

router = APIRouter(tags=["plans"])


@router.get("/v1/plans", response_model=list[PlanResponse])
async def list_plans(
    identity: Annotated[IdentityContext, Depends(get_identity)],
    plans: Annotated[PlanService, Depends(get_plan_service)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[PlanResponse]:
    rows = await plans.list_plans(identity, limit=limit)
    return [PlanResponse.from_domain(row) for row in rows]


@router.post("/v1/plans", response_model=PlanResponse, status_code=201)
async def propose_plan(
    body: PlanCreateRequest,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    plans: Annotated[PlanService, Depends(get_plan_service)],
) -> PlanResponse:
    plan = await plans.propose(
        identity,
        goal=body.goal,
        steps=body.steps,
        harness_version=body.harness_version,
        model_config=body.model_options,
        budget=body.budget,
    )
    return PlanResponse.from_domain(plan)


@router.get("/v1/plans/{plan_id}", response_model=PlanResponse)
async def get_plan(
    plan_id: str,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    plans: Annotated[PlanService, Depends(get_plan_service)],
) -> PlanResponse:
    return PlanResponse.from_domain(await plans.get(identity, plan_id))


@router.post("/v1/plans/{plan_id}/decision", response_model=PlanResponse)
async def decide_plan(
    plan_id: str,
    body: PlanDecisionRequest,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    plans: Annotated[PlanService, Depends(get_plan_service)],
) -> PlanResponse:
    plan = await plans.decide(identity, plan_id, approve=body.approve, message=body.message)
    return PlanResponse.from_domain(plan)
