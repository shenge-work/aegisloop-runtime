from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from aegisloop import __version__
from aegisloop.api.routes import approvals, benchmarks, health, tasks
from aegisloop.application.approvals import ApprovalService
from aegisloop.application.tasks import TaskService
from aegisloop.core.config import get_settings
from aegisloop.domain.errors import (
    Conflict,
    DomainError,
    Forbidden,
    InvalidTransition,
    ResourceNotFound,
)
from aegisloop.infrastructure.persistence.governance import (
    InMemoryApprovalStore,
    InMemoryAuditStore,
    PostgresApprovalStore,
    PostgresAuditStore,
)
from aegisloop.infrastructure.persistence.in_memory import (
    InMemoryEventStore,
    InMemoryTaskRepository,
)
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.observability.tracing import configure_observability


def create_app() -> FastAPI:
    settings = get_settings()
    configure_observability(settings)

    database: PostgresDatabase | None = None
    if settings.persistence_backend == "postgres":
        database = PostgresDatabase(settings.database_url)
        task_service = TaskService(unit_of_work=database.unit_of_work)
        approval_service = ApprovalService(
            PostgresApprovalStore(database.sessionmaker),
            PostgresAuditStore(database.sessionmaker),
        )
        persistence_name = "postgres"
    else:
        task_service = TaskService(InMemoryTaskRepository(), InMemoryEventStore())
        approval_service = ApprovalService(InMemoryApprovalStore(), InMemoryAuditStore())
        persistence_name = "in-memory"

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if database is not None:
            await database.ping()
        yield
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
    app.state.database = database
    app.state.persistence_name = persistence_name

    status_by_error = {
        ResourceNotFound: 404,
        Conflict: 409,
        InvalidTransition: 409,
        Forbidden: 403,
    }

    @app.exception_handler(DomainError)
    async def handle_domain_error(_request: Request, exc: DomainError) -> JSONResponse:
        status_code = next(
            (code for error_type, code in status_by_error.items() if isinstance(exc, error_type)),
            400,
        )
        return JSONResponse(status_code=status_code, content={"detail": str(exc)})

    @app.get("/v1/info", tags=["system"])
    async def info() -> dict[str, str]:
        return {"name": settings.app_name, "version": __version__, "runtime": "scaffold"}

    app.include_router(health.router)
    app.include_router(tasks.router)
    app.include_router(approvals.router)
    app.include_router(benchmarks.router)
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
