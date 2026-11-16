from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ai_ops.tools.base import ToolErrorCode, ToolExecutionError


class ServiceHealth(BaseModel):
    model_config = ConfigDict(frozen=True)

    service_name: str
    status: Literal["healthy", "degraded", "unavailable"]
    instances: int = Field(ge=0)
    healthy_instances: int = Field(ge=0)
    error_rate: float = Field(ge=0, le=1)
    latency_p95_ms: float = Field(ge=0)
    cpu_percent: float = Field(ge=0, le=100)
    memory_percent: float = Field(ge=0, le=100)
    observed_at: datetime


class LogEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    timestamp: datetime
    level: Literal["INFO", "WARNING", "ERROR"]
    message: str


class Deployment(BaseModel):
    model_config = ConfigDict(frozen=True)

    version: str
    deployed_at: datetime
    status: Literal["active", "superseded"]
    description: str


class ServiceSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    health: ServiceHealth
    logs: tuple[LogEntry, ...]
    deployments: tuple[Deployment, ...]


class SimulatorEnvironment:
    def __init__(self, services: tuple[ServiceSnapshot, ...]) -> None:
        self._services = {service.health.service_name: service for service in services}

    def get_service(self, service_name: str) -> ServiceSnapshot:
        service = self._services.get(service_name)
        if service is None:
            raise ToolExecutionError(
                ToolErrorCode.SERVICE_NOT_FOUND,
                "Service does not exist in the simulator",
            )
        return service
