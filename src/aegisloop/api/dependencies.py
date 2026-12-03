from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from aegisloop.application.approvals import ApprovalService
from aegisloop.application.memory import MemoryService
from aegisloop.application.roles import RoleGrantService
from aegisloop.application.tasks import TaskService
from aegisloop.application.tenancy import QuotaService
from aegisloop.application.triggers import TriggerService
from aegisloop.core.config import Settings, get_settings
from aegisloop.security.authz import Authorizer
from aegisloop.security.identity import IdentityContext
from aegisloop.security.jwt import InvalidToken
from aegisloop.security.kernel import KernelContext
from aegisloop.security.provider import resolve_identity

bearer = HTTPBearer(auto_error=False)


def get_approval_service(request: Request) -> ApprovalService:
    return request.app.state.approval_service


def get_memory_service(request: Request) -> MemoryService:
    return request.app.state.memory_service


def get_task_service(request: Request) -> TaskService:
    return request.app.state.task_service


def get_plan_service(request: Request):
    return request.app.state.plan_service


def get_trigger_service(request: Request) -> TriggerService:
    return request.app.state.trigger_service


def get_role_grant_service(request: Request) -> RoleGrantService:
    return request.app.state.role_grant_service


def get_quota_service(request: Request) -> QuotaService:
    return request.app.state.quota_service


def get_tenant_store(request: Request):
    return request.app.state.tenant_store


def get_meter_reader(request: Request):
    return request.app.state.meter_reader


def get_audit_store(request: Request):
    return request.app.state.audit_store


def get_authorizer(request: Request) -> Authorizer:
    return request.app.state.authorizer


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


def get_kernel_context(
    identity: Annotated[IdentityContext, Depends(get_identity)],
    request: Request,
) -> KernelContext:
    """One envelope per request: identity plus trace correlation.

    A caller-supplied trace id is honoured only as a correlation label; it never
    influences authorization.
    """

    return KernelContext.from_identity(
        identity,
        trace_id=request.headers.get("X-Trace-Id"),
        request_id=request.headers.get("X-Request-Id"),
    )
