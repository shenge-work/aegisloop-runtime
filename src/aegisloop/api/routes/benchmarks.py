"""Benchmark reports are produced by batch jobs; expose them read-only.

The POST endpoint remains a 501 until the matrix is dispatched as a real runtime
task. The console only needs the committed report files, and reading those is
safer than pretending a run started.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from aegisloop.api.dependencies import get_identity
from aegisloop.application.benchmark_reports import BenchmarkReportStore
from aegisloop.domain.errors import ResourceNotFound
from aegisloop.security.identity import IdentityContext

router = APIRouter(prefix="/v1/benchmark-runs", tags=["benchmark"])


def _store() -> BenchmarkReportStore:
    from aegisloop.core.config import get_settings

    return BenchmarkReportStore(get_settings().benchmark_report_dir)


@router.get("")
async def list_benchmark_runs(
    _identity: Annotated[IdentityContext, Depends(get_identity)],
) -> list[dict]:
    return _store().list_reports()


@router.get("/{run_id}")
async def get_benchmark_run(
    run_id: str,
    _identity: Annotated[IdentityContext, Depends(get_identity)],
) -> dict:
    report = _store().get_report(run_id)
    if report is None:
        raise ResourceNotFound("benchmark report")
    return report


@router.post("")
async def start_benchmark(
    _identity: Annotated[IdentityContext, Depends(get_identity)],
) -> JSONResponse:
    return JSONResponse(
        status_code=501,
        content={
            "detail": (
                "Benchmark execution is not implemented in the scaffold. "
                "Use benchmark.runners.matrix to generate a reproducible execution plan."
            )
        },
    )
