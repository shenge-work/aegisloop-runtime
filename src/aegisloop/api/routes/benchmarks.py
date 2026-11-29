from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from aegisloop.api.dependencies import get_identity
from aegisloop.security.identity import IdentityContext

router = APIRouter(prefix="/v1/benchmark-runs", tags=["benchmark"])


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
