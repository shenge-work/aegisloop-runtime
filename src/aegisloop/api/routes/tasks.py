from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from aegisloop.api.dependencies import get_identity, get_task_service
from aegisloop.api.schemas import EventResponse, TaskCreateRequest, TaskResponse
from aegisloop.application.tasks import TaskService
from aegisloop.security.identity import IdentityContext

router = APIRouter(prefix="/v1/tasks", tags=["tasks"])


@router.post("", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def create_task(
    body: TaskCreateRequest,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    service: Annotated[TaskService, Depends(get_task_service)],
) -> TaskResponse:
    task = await service.create_task(identity, **body.model_dump(by_alias=True))
    return TaskResponse.from_domain(task)


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task(
    task_id: str,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    service: Annotated[TaskService, Depends(get_task_service)],
) -> TaskResponse:
    return TaskResponse.from_domain(await service.get_task(identity, task_id))


@router.get("/{task_id}/events", response_model=list[EventResponse])
async def list_events(
    task_id: str,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    service: Annotated[TaskService, Depends(get_task_service)],
    after: Annotated[int, Query(ge=0)] = 0,
) -> list[EventResponse]:
    events = await service.list_events(identity, task_id, after)
    return [EventResponse.from_domain(event) for event in events]


@router.post("/{task_id}/cancel", response_model=TaskResponse)
async def cancel_task(
    task_id: str,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    service: Annotated[TaskService, Depends(get_task_service)],
) -> TaskResponse:
    return TaskResponse.from_domain(await service.cancel_task(identity, task_id))
