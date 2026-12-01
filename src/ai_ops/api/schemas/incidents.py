from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    StringConstraints,
    model_validator,
)

from ai_ops.domain.incidents import IncidentSeverity, IncidentStatus

Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
Service = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
Description = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)
]


class IncidentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title
    service: Service
    severity: IncidentSeverity
    description: Description
    started_at: AwareDatetime


class IncidentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    service: Service | None = None
    severity: IncidentSeverity | None = None
    description: Description | None = None
    status: IncidentStatus | None = None
    started_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def validate_supplied_fields(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one field must be supplied")
        for field in self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class IncidentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    service: str
    severity: IncidentSeverity
    description: str
    status: IncidentStatus
    started_at: datetime
    created_at: datetime
    updated_at: datetime


class IncidentPage(BaseModel):
    items: list[IncidentResponse]
    limit: int
    offset: int
