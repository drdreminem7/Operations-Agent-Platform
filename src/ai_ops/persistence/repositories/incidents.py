from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.api.schemas.incidents import IncidentCreate, IncidentUpdate
from ai_ops.domain.incidents import IncidentSeverity, IncidentStatus
from ai_ops.persistence.models import Incident


class IncidentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, data: IncidentCreate) -> Incident:
        incident = Incident(**data.model_dump())
        self.session.add(incident)
        await self.session.flush()
        await self.session.refresh(incident)
        return incident

    async def get(self, incident_id: UUID) -> Incident | None:
        return await self.session.get(Incident, incident_id)

    async def list(
        self,
        limit: int,
        offset: int,
        service: str | None,
        status: IncidentStatus | None,
        severity: IncidentSeverity | None,
    ) -> list[Incident]:
        query = select(Incident)
        if service is not None:
            query = query.where(Incident.service == service)
        if status is not None:
            query = query.where(Incident.status == status)
        if severity is not None:
            query = query.where(Incident.severity == severity)
        result = await self.session.scalars(
            query.order_by(Incident.created_at.desc(), Incident.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result)

    async def update(self, incident_id: UUID, data: IncidentUpdate) -> Incident | None:
        incident = await self.session.scalar(
            select(Incident).where(Incident.id == incident_id).with_for_update()
        )
        if incident is None:
            return None
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(incident, field, value)
        await self.session.flush()
        await self.session.refresh(incident)
        return incident
