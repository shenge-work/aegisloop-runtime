"""Approval endpoints. Decisions require a separate scope and a separate person."""

from typing import Annotated

from fastapi import APIRouter, Depends

from aegisloop.api.dependencies import get_approval_service, get_identity, get_task_service
from aegisloop.api.schemas import ApprovalDecisionRequest, ApprovalRequest, ApprovalResponse
from aegisloop.application.approvals import ApprovalService
from aegisloop.application.tasks import TaskService
from aegisloop.security.identity import IdentityContext

router = APIRouter(tags=["approvals"])


@router.post("/v1/tasks/{task_id}/approvals", response_model=ApprovalResponse)
async def request_approval(
    task_id: str,
    body: ApprovalRequest,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    tasks: Annotated[TaskService, Depends(get_task_service)],
    approvals: Annotated[ApprovalService, Depends(get_approval_service)],
) -> ApprovalResponse:
    task = await tasks.get_task(identity, task_id)
    approval = await approvals.request(
        identity,
        task,
        action=body.action,
        required_scope=body.required_scope,
        trace_id=body.trace_id,
    )
    return ApprovalResponse.from_domain(approval)


@router.post("/v1/approvals/{approval_id}/decision", response_model=ApprovalResponse)
async def decide(
    approval_id: str,
    body: ApprovalDecisionRequest,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    approvals: Annotated[ApprovalService, Depends(get_approval_service)],
) -> ApprovalResponse:
    approval = await approvals.decide(
        identity, approval_id, approve=body.approve, trace_id=body.trace_id
    )
    return ApprovalResponse.from_domain(approval)


@router.post("/v1/approvals/{approval_id}/consume", response_model=ApprovalResponse)
async def consume(
    approval_id: str,
    body: ApprovalRequest,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    approvals: Annotated[ApprovalService, Depends(get_approval_service)],
) -> ApprovalResponse:
    approval = await approvals.consume(
        identity,
        approval_id,
        action=body.action,
        required_scope=body.required_scope,
        trace_id=body.trace_id,
    )
    return ApprovalResponse.from_domain(approval)
