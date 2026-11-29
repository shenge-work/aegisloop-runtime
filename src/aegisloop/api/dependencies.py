import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from aegisloop.application.tasks import TaskService
from aegisloop.core.config import Settings, get_settings
from aegisloop.security.identity import IdentityContext

bearer = HTTPBearer(auto_error=False)


def get_task_service(request: Request) -> TaskService:
    return request.app.state.task_service


def get_identity(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> IdentityContext:
    if settings.app_env != "local":
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Configure the production OIDC/JWT identity provider",
        )
    if credentials is None or not secrets.compare_digest(
        credentials.credentials, settings.local_dev_token
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Valid local development credentials required",
        )
    return IdentityContext(
        subject="local-dev-subject",
        tenant_id=settings.local_tenant_id,
        user_id=settings.local_user_id,
        scopes=frozenset({"tasks:read", "tasks:write", "benchmark:write"}),
        session_id=None,
        policy_version="local-v1",
    )
