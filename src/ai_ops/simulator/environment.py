from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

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
    restart_count: int = 0
    revision: int = 0


class SimulatorEnvironment:
    def __init__(
        self,
        services: tuple[ServiceSnapshot, ...],
        deployment_health: dict[tuple[str, str], ServiceHealth] | None = None,
    ) -> None:
        self._services = {service.health.service_name: service for service in services}
        self._deployment_health = dict(deployment_health or {})
        self._instance_id = uuid4()

    def get_service(self, service_name: str) -> ServiceSnapshot:
        service = self._services.get(service_name)
        if service is None:
            raise ToolExecutionError(
                ToolErrorCode.SERVICE_NOT_FOUND,
                "Service does not exist in the simulator",
            )
        return service

    def restart_service(self, service_name: str) -> int:
        service = self.get_service(service_name)
        count = service.restart_count + 1
        self._services[service_name] = service.model_copy(
            update={"restart_count": count, "revision": service.revision + 1}
        )
        return count

    def rollback_version(self, service_name: str, target_version: str) -> str:
        service = self.get_service(service_name)
        if not any(
            deployment.version == target_version and deployment.status == "superseded"
            for deployment in service.deployments
        ):
            raise ToolExecutionError(
                ToolErrorCode.DEPLOYMENT_NOT_FOUND,
                "Rollback target must be a superseded simulator deployment",
            )
        return f"{self._instance_id}:{service.revision}"

    def rollback_deployment(self, service_name: str, target_version: str) -> None:
        self.rollback_version(service_name, target_version)
        service = self.get_service(service_name)
        deployments = tuple(
            deployment.model_copy(
                update={
                    "status": "active"
                    if deployment.version == target_version
                    else "superseded"
                }
            )
            for deployment in service.deployments
        )
        health = self._deployment_health.get(
            (service_name, target_version), service.health
        )
        self._services[service_name] = service.model_copy(
            update={
                "deployments": deployments,
                "health": health.model_copy(update={"observed_at": datetime.now(UTC)}),
                "revision": service.revision + 1,
            }
        )
