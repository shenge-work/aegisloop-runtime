from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from aegisloop.application.approvals import ApprovalService
from aegisloop.application.tasks import TaskService
from aegisloop.core.config import Settings, get_settings
from aegisloop.security.identity import IdentityContext
from aegisloop.security.jwt import InvalidToken
from aegisloop.security.provider import resolve_identity

bearer = HTTPBearer(auto_error=False)


def get_approval_service(request: Request) -> ApprovalService:
    return request.app.state.approval_service


def get_task_service(request: Request) -> TaskService:
    return request.app.state.task_service


def get_identity(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> IdentityContext:
    try:
        return resolve_identity(settings, credentials.credentials if credentials else None)
    except InvalidToken as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Valid credentials required",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
