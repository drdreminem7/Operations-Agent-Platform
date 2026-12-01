from typing import Annotated

from fastapi import APIRouter, Depends, Response
from prometheus_client import CONTENT_TYPE_LATEST
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.api.dependencies import get_session
from ai_ops.metrics import collect_metrics

router = APIRouter(tags=["observability"])


@router.get("/metrics", response_class=Response)
async def metrics(session: Annotated[AsyncSession, Depends(get_session)]) -> Response:
    return Response(
        content=await collect_metrics(session), media_type=CONTENT_TYPE_LATEST
    )
