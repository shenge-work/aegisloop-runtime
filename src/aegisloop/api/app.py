from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from aegisloop import __version__
from aegisloop.api.routes import (
    approvals,
    authz,
    benchmarks,
    governance,
    health,
    memories,
    plans,
    tasks,
    triggers,
)
from aegisloop.application.approvals import ApprovalService
from aegisloop.application.memory import MemoryService
from aegisloop.application.plans import PlanService
from aegisloop.application.roles import RoleGrantService
from aegisloop.application.tasks import TaskService
from aegisloop.application.tenancy import QuotaService
from aegisloop.application.triggers import TriggerService
from aegisloop.core.config import get_settings
from aegisloop.domain.errors import (
    Conflict,
    DomainError,
    Forbidden,
    InvalidTransition,
    QueueSaturated,
    ResourceNotFound,
)
from aegisloop.domain.tenancy import QuotaExceeded
from aegisloop.infrastructure.models.embeddings import build_embedding_provider
from aegisloop.infrastructure.persistence.approval_resume import PostgresApprovalResumer
from aegisloop.infrastructure.persistence.governance import (
    InMemoryApprovalStore,
    InMemoryAuditStore,
    PostgresApprovalStore,
    PostgresAuditStore,
)
from aegisloop.infrastructure.persistence.grants import (
    InMemoryRoleGrantStore,
    PostgresRoleGrantStore,
)
from aegisloop.infrastructure.persistence.in_memory import (
    InMemoryAttemptQueue,
    InMemoryEventStore,
    InMemoryTaskRepository,
)
from aegisloop.infrastructure.persistence.kernel import (
    InMemoryMeterStore,
    InMemoryQuotaCounter,
    InMemoryTenantStore,
    PostgresMeterReader,
    PostgresQuotaCounter,
    PostgresTenantStore,
)
from aegisloop.infrastructure.persistence.memory import PostgresMemoryStore
from aegisloop.infrastructure.persistence.outbox import PostgresOutboxStore
from aegisloop.infrastructure.persistence.plans import InMemoryPlanStore, PostgresPlanStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.infrastructure.persistence.triggers import (
    InMemoryTriggerStore,
    PostgresTriggerStore,
)
from aegisloop.infrastructure.streaming import MemoryEventListener, PostgresEventListener
from aegisloop.memory.store import InMemoryMemoryStore
from aegisloop.observability.telemetry import Telemetry
from aegisloop.observability.tracing import configure_observability
from aegisloop.security.authz import Authorizer, parse_tenant_role_map

CONSOLE_PAGE = Path(__file__).resolve().parents[3] / "web" / "console.html"
CONSOLE_AVAILABLE = CONSOLE_PAGE.is_file()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_observability(settings)
    telemetry = Telemetry()

    database: PostgresDatabase | None = None
    base_role_map = parse_tenant_role_map(settings.authz_tenant_role_map)
    if settings.persistence_backend == "postgres":
        database = PostgresDatabase(
            settings.database_url, max_payload_bytes=settings.event_payload_max_bytes
        )
        tenant_store = PostgresTenantStore(database.sessionmaker)
        quota_service = QuotaService(tenant_store, PostgresQuotaCounter(database.sessionmaker))
        meter_reader = PostgresMeterReader(database.sessionmaker)
        audit_store = PostgresAuditStore(database.sessionmaker)
        memory_service = MemoryService(
            PostgresMemoryStore(database.sessionmaker),
            build_embedding_provider(
                provider=settings.embedding_provider,
                model=settings.embedding_model,
                dim=settings.embedding_dim,
                base_url=settings.embedding_base_url,
                api_key=settings.embedding_api_key,
                timeout_seconds=settings.embedding_timeout_seconds,
                proxy=settings.llm_proxy,
            ),
        )
        authorizer = Authorizer(
            settings.authz_mode,
            policy_version=settings.authz_policy_version,
            tenant_role_map=base_role_map,
        )
        role_grant_service = RoleGrantService(
            PostgresRoleGrantStore(database.sessionmaker), base_map=base_role_map
        )
        task_service = TaskService(
            unit_of_work=database.unit_of_work,
            attempts=database.attempt_queue,
            quota=quota_service,
            max_inflight=settings.worker_max_inflight,
            authorizer=authorizer,
            audit_store=audit_store,
        )
        approval_service = ApprovalService(
            PostgresApprovalStore(database.sessionmaker),
            audit_store,
            resume=PostgresApprovalResumer(database.sessionmaker).resume,
            authorizer=authorizer,
            outbox=PostgresOutboxStore(database.sessionmaker),
        )
        trigger_service = TriggerService(PostgresTriggerStore(database.sessionmaker))
        plan_service = PlanService(
            PostgresPlanStore(database.sessionmaker),
            task_service,
            audit=audit_store,
            authorizer=authorizer,
            ttl_seconds=settings.plan_approval_ttl_seconds,
        )
        event_listener: MemoryEventListener | PostgresEventListener = PostgresEventListener(
            settings.database_url
        )
        persistence_name = "postgres"
    else:
        task_repository = InMemoryTaskRepository()
        meter_store = InMemoryMeterStore()
        tenant_store = InMemoryTenantStore()
        quota_service = QuotaService(
            tenant_store, InMemoryQuotaCounter(tasks=task_repository, meter=meter_store)
        )
        meter_reader = meter_store
        audit_store = InMemoryAuditStore()
        memory_service = MemoryService(
            InMemoryMemoryStore(),
            build_embedding_provider(
                provider=settings.embedding_provider,
                model=settings.embedding_model,
                dim=settings.embedding_dim,
                base_url=settings.embedding_base_url,
                api_key=settings.embedding_api_key,
                timeout_seconds=settings.embedding_timeout_seconds,
                proxy=settings.llm_proxy,
            ),
        )
        authorizer = Authorizer(
            settings.authz_mode,
            policy_version=settings.authz_policy_version,
            tenant_role_map=base_role_map,
        )
        role_grant_service = RoleGrantService(InMemoryRoleGrantStore(), base_map=base_role_map)
        event_listener = MemoryEventListener()
        task_service = TaskService(
            task_repository,
            InMemoryEventStore(
                max_payload_bytes=settings.event_payload_max_bytes, signal=event_listener
            ),
            attempts=InMemoryAttemptQueue(),
            quota=quota_service,
            max_inflight=settings.worker_max_inflight,
            authorizer=authorizer,
            audit_store=audit_store,
        )
        approval_service = ApprovalService(
            InMemoryApprovalStore(), audit_store, authorizer=authorizer
        )
        trigger_service = TriggerService(InMemoryTriggerStore())
        plan_service = PlanService(
            InMemoryPlanStore(),
            task_service,
            audit=audit_store,
            authorizer=authorizer,
            ttl_seconds=settings.plan_approval_ttl_seconds,
        )
        persistence_name = "in-memory"

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if database is not None:
            await database.ping()
        await role_grant_service.refresh(authorizer)
        yield
        if isinstance(event_listener, PostgresEventListener):
            await event_listener.close()
        if database is not None:
            await database.dispose()

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="Durable, auditable runtime for long-running agent tasks.",
        lifespan=lifespan,
    )
    app.state.task_service = task_service
    app.state.approval_service = approval_service
    app.state.trigger_service = trigger_service
    app.state.role_grant_service = role_grant_service
    app.state.plan_service = plan_service
    app.state.database = database
    app.state.persistence_name = persistence_name
    app.state.quota_service = quota_service
    app.state.tenant_store = tenant_store
    app.state.meter_reader = meter_reader
    app.state.audit_store = audit_store
    app.state.memory_service = memory_service
    app.state.authorizer = authorizer
    app.state.telemetry = telemetry
    app.state.event_listener = event_listener

    status_by_error = {
        ResourceNotFound: 404,
        Conflict: 409,
        InvalidTransition: 409,
        Forbidden: 403,
        QuotaExceeded: 429,
        QueueSaturated: 429,
    }

    @app.exception_handler(DomainError)
    async def handle_domain_error(_request: Request, exc: DomainError) -> JSONResponse:
        status_code = next(
            (code for error_type, code in status_by_error.items() if isinstance(exc, error_type)),
            400,
        )
        if isinstance(exc, QueueSaturated):
            telemetry.record_admission_rejection()
            retry_after = max(1, int(settings.admission_retry_after_seconds))
            return JSONResponse(
                status_code=status_code,
                content={
                    "detail": str(exc),
                    "code": exc.code,
                    "limit": exc.limit,
                    "used": exc.used,
                    "retry_after_seconds": retry_after,
                },
                headers={"Retry-After": str(retry_after)},
            )
        return JSONResponse(status_code=status_code, content={"detail": str(exc)})

    @app.get("/v1/info", tags=["system"])
    async def info() -> dict[str, str]:
        return {"name": settings.app_name, "version": __version__, "runtime": "scaffold"}

    @app.get("/console", include_in_schema=False)
    async def console() -> FileResponse:
        """Serve the read-only control-plane console from the same origin as the API."""
        if not CONSOLE_AVAILABLE:
            raise HTTPException(status_code=404, detail="console not found")
        return FileResponse(CONSOLE_PAGE, media_type="text/html")

    app.include_router(health.router)
    app.include_router(tasks.router)
    app.include_router(approvals.router)
    app.include_router(governance.router)
    app.include_router(benchmarks.router)
    app.include_router(triggers.router)
    app.include_router(plans.router)
    app.include_router(memories.router)
    app.include_router(authz.router)
    return app


def run() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "aegisloop.api.app:create_app",
        factory=True,
        host=settings.api_host,
        port=settings.api_port,
    )
