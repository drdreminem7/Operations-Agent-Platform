from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.api.dependencies import get_session
from ai_ops.api.schemas.incidents import (
    IncidentCreate,
    IncidentPage,
    IncidentResponse,
    IncidentUpdate,
)
from ai_ops.domain.incidents import IncidentSeverity, IncidentStatus
from ai_ops.persistence.repositories.incidents import IncidentRepository

router = APIRouter(prefix="/incidents", tags=["incidents"])
Session = Annotated[AsyncSession, Depends(get_session)]


@router.post("", response_model=IncidentResponse, status_code=status.HTTP_201_CREATED)
async def create_incident(
    data: IncidentCreate, session: Session, response: Response
) -> IncidentResponse:
    async with session.begin():
        incident = await IncidentRepository(session).create(data)
        result = IncidentResponse.model_validate(incident)
    response.headers["Location"] = f"/incidents/{result.id}"
    return result


@router.get("", response_model=IncidentPage)
async def list_incidents(
    session: Session,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    service: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    status: IncidentStatus | None = None,
    severity: IncidentSeverity | None = None,
) -> IncidentPage:
    incidents = await IncidentRepository(session).list(
        limit, offset, service, status, severity
    )
    return IncidentPage(
        items=[IncidentResponse.model_validate(item) for item in incidents],
        limit=limit,
        offset=offset,
    )


@router.get("/{incident_id}", response_model=IncidentResponse)
async def get_incident(incident_id: UUID, session: Session) -> IncidentResponse:
    incident = await IncidentRepository(session).get(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return IncidentResponse.model_validate(incident)


@router.patch("/{incident_id}", response_model=IncidentResponse)
async def update_incident(
    incident_id: UUID, data: IncidentUpdate, session: Session
) -> IncidentResponse:
    async with session.begin():
        incident = await IncidentRepository(session).update(incident_id, data)
        if incident is None:
            raise HTTPException(status_code=404, detail="Incident not found")
        result = IncidentResponse.model_validate(incident)
    return result
