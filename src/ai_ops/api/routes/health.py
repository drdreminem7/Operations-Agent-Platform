"""Liveness and readiness routes."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from ai_ops import __version__
from ai_ops.api.dependencies import DatabaseHealth, get_database

router = APIRouter(tags=["system"])


class HealthResponse(BaseModel):
    """Response returned by health probes."""

    status: Literal["ok", "ready"]
    version: str


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Report process liveness without checking external dependencies."""

    return HealthResponse(status="ok", version=__version__)


@router.get("/ready", response_model=HealthResponse)
async def ready(
    database: Annotated[DatabaseHealth, Depends(get_database)],
) -> HealthResponse:
    """Report whether required dependencies can serve application traffic."""

    try:
        await database.check_connection()
    except Exception as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable",
        ) from error

    return HealthResponse(status="ready", version=__version__)
