from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from aegisloop import __version__
from aegisloop.api.routes import benchmarks, health, tasks
from aegisloop.application.tasks import TaskService
from aegisloop.core.config import get_settings
from aegisloop.domain.errors import (
    Conflict,
    DomainError,
    Forbidden,
    InvalidTransition,
    ResourceNotFound,
)
from aegisloop.infrastructure.persistence.in_memory import (
    InMemoryEventStore,
    InMemoryTaskRepository,
)
from aegisloop.observability.tracing import configure_observability


def create_app() -> FastAPI:
    settings = get_settings()
    configure_observability(settings)
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="Durable, auditable runtime for long-running agent tasks.",
    )
    app.state.task_service = TaskService(InMemoryTaskRepository(), InMemoryEventStore())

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
