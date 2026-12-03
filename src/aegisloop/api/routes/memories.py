"""Read and forget the caller's own memories.

Writes stay with the control plane: a task outcome becomes an episodic memory. The
model never gains a "remember" verb, and no API lets one user write into another
user's memory space.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from aegisloop.api.dependencies import get_identity, get_memory_service
from aegisloop.api.schemas import MemoryResponse
from aegisloop.application.memory import MemoryService
from aegisloop.domain.errors import Forbidden
from aegisloop.security.identity import IdentityContext

router = APIRouter(prefix="/v1/memories", tags=["memory"])


def _require(identity: IdentityContext, scope: str) -> None:
    if scope not in identity.scopes:
        raise Forbidden(f"scope {scope} is required")


@router.get("", response_model=list[MemoryResponse])
async def list_memories(
    identity: Annotated[IdentityContext, Depends(get_identity)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[MemoryResponse]:
    _require(identity, "tasks:read")
    records = await service.list_for(identity, limit=limit)
    return [MemoryResponse.from_domain(record) for record in records]


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def forget_memory(
    memory_id: str,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> Response:
    _require(identity, "tasks:write")
    await service.forget(identity, memory_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
