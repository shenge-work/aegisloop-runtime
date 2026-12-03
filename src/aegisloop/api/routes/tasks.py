import asyncio
import time
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import StreamingResponse

from aegisloop.api.dependencies import get_identity, get_kernel_context, get_task_service
from aegisloop.api.schemas import (
    EventResponse,
    TaskCreateRequest,
    TaskResponse,
    TaskTraceResponse,
)
from aegisloop.application.tasks import TaskService
from aegisloop.domain.enums import TaskStatus
from aegisloop.domain.models import TaskEvent
from aegisloop.security.identity import IdentityContext
from aegisloop.security.kernel import KernelContext

router = APIRouter(prefix="/v1/tasks", tags=["tasks"])

TERMINAL_STATUSES = {TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELED}
SSE_POLL_SECONDS = 0.5
SSE_KEEPALIVE_SECONDS = 15.0


def _resolve_cursor(after: int, last_event_id: str | None) -> int:
    if not last_event_id:
        return after
    try:
        return max(after, int(last_event_id))
    except ValueError:
        return after


def _sse_frame(event: TaskEvent) -> str:
    data = EventResponse.from_domain(event).model_dump_json()
    return f"id: {event.event_seq}\nevent: {event.event_type}\ndata: {data}\n\n"


async def _event_stream(
    request: Request,
    service: TaskService,
    identity: IdentityContext,
    task_id: str,
    after: int,
    listener: object | None = None,
) -> AsyncIterator[str]:
    cursor = after
    last_write = time.monotonic()
    subscription = listener.subscribe(task_id) if listener is not None else None  # type: ignore[attr-defined]
    try:
        yield "retry: 1000\n\n"
        while True:
            if await request.is_disconnected():
                return
            events = await service.list_events(identity, task_id, cursor)
            for event in events:
                cursor = event.event_seq
                last_write = time.monotonic()
                yield _sse_frame(event)
            task = await service.get_task(identity, task_id)
            if task.status in TERMINAL_STATUSES:
                # Re-read once: the terminal event may have committed after the first query.
                tail = await service.list_events(identity, task_id, cursor)
                for event in tail:
                    cursor = event.event_seq
                    yield _sse_frame(event)
                if not tail:
                    return
            notified = False
            if subscription is not None:
                notified = await subscription.wait(SSE_KEEPALIVE_SECONDS)
            else:
                await asyncio.sleep(SSE_POLL_SECONDS)
            if notified:
                last_write = time.monotonic()
            elif time.monotonic() - last_write >= SSE_KEEPALIVE_SECONDS:
                last_write = time.monotonic()
                yield ": keep-alive\n\n"
    finally:
        if subscription is not None:
            subscription.close()


@router.post("", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def create_task(
    body: TaskCreateRequest,
    identity: Annotated[KernelContext, Depends(get_kernel_context)],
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


@router.get("/{task_id}/stream")
async def stream_task_events(
    task_id: str,
    request: Request,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    service: Annotated[TaskService, Depends(get_task_service)],
    after: Annotated[int, Query(ge=0)] = 0,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    """Server-sent events with a resumable cursor.

    `Last-Event-ID` takes precedence over `after`, matching the browser EventSource
    reconnect behaviour. Ownership is checked before the stream starts, so an
    unauthorized caller never receives a 200 it can keep open.
    """

    await service.get_task(identity, task_id)
    cursor = _resolve_cursor(after, last_event_id)
    return StreamingResponse(
        _event_stream(
            request,
            service,
            identity,
            task_id,
            cursor,
            getattr(request.app.state, "event_listener", None),
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{task_id}/trace", response_model=TaskTraceResponse)
async def get_task_trace(
    task_id: str,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    service: Annotated[TaskService, Depends(get_task_service)],
) -> TaskTraceResponse:
    task = await service.get_task(identity, task_id)
    events = await service.list_events(identity, task_id)
    return TaskTraceResponse.from_events(task, events)


@router.post("/{task_id}/cancel", response_model=TaskResponse)
async def cancel_task(
    task_id: str,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    service: Annotated[TaskService, Depends(get_task_service)],
) -> TaskResponse:
    return TaskResponse.from_domain(await service.cancel_task(identity, task_id))
