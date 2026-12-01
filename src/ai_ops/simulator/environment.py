from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.tools.base import ToolErrorCode, ToolExecutionError


class MetricSample(BaseModel):
    model_config = ConfigDict(frozen=True)

    observed_at: datetime
    cpu_percent: float = Field(ge=0, le=100)
    memory_percent: float = Field(ge=0, le=100)
    connection_pool_percent: float = Field(default=30, ge=0, le=100)
    queued_jobs: int = Field(default=0, ge=0)
    rate_limited_requests: int = Field(default=0, ge=0)
    config_errors: int = Field(default=0, ge=0)
    flag_errors: int = Field(default=0, ge=0)


class DependencyHealth(BaseModel):
    model_config = ConfigDict(frozen=True)

    service_name: str
    error_rate: float = Field(ge=0, le=1)


class HealthTelemetry(BaseModel):
    model_config = ConfigDict(frozen=True)

    metrics: tuple[MetricSample, ...]
    dependencies: tuple[DependencyHealth, ...] = ()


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
    telemetry: HealthTelemetry | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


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

    def _fixture(self, service_name: str) -> ServiceSnapshot:
        service = self._services.get(service_name)
        if service is None:
            raise ToolExecutionError(
                ToolErrorCode.SERVICE_NOT_FOUND,
                "Service does not exist in the simulator",
            )
        return service

    async def get_service(
        self, service_name: str, session: AsyncSession | None = None
    ) -> ServiceSnapshot:
        return self._fixture(service_name)

    def _restarted(self, service: ServiceSnapshot) -> ServiceSnapshot:
        return service.model_copy(
            update={
                "restart_count": service.restart_count + 1,
                "revision": service.revision + 1,
            }
        )

    async def restart_service(
        self, service_name: str, session: AsyncSession | None = None
    ) -> int:
        updated = self._restarted(self._fixture(service_name))
        self._services[service_name] = updated
        return updated.restart_count

    def _rollback_version(
        self, service: ServiceSnapshot, target_version: str, generation: UUID
    ) -> str:
        if not any(
            deployment.version == target_version and deployment.status == "superseded"
            for deployment in service.deployments
        ):
            raise ToolExecutionError(
                ToolErrorCode.DEPLOYMENT_NOT_FOUND,
                "Rollback target must be a superseded simulator deployment",
            )
        return f"{generation}:{service.revision}"

    async def rollback_version(
        self,
        service_name: str,
        target_version: str,
        session: AsyncSession | None = None,
    ) -> str:
        return self._rollback_version(
            self._fixture(service_name), target_version, self._instance_id
        )

    def _rolled_back(
        self,
        service: ServiceSnapshot,
        target_version: str,
        generation: UUID,
        expected_version: str | None,
    ) -> ServiceSnapshot:
        if (
            expected_version is not None
            and expected_version != f"{generation}:{service.revision}"
        ):
            raise ToolExecutionError(
                ToolErrorCode.APPROVAL_STALE, "Simulator changed since approval"
            )
        self._rollback_version(service, target_version, generation)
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
            (service.health.service_name, target_version), service.health
        )
        return service.model_copy(
            update={
                "deployments": deployments,
                "health": health.model_copy(update={"observed_at": datetime.now(UTC)}),
                "revision": service.revision + 1,
            }
        )

    async def rollback_deployment(
        self,
        service_name: str,
        target_version: str,
        session: AsyncSession | None = None,
        *,
        expected_version: str | None = None,
    ) -> None:
        self._services[service_name] = self._rolled_back(
            self._fixture(service_name),
            target_version,
            self._instance_id,
            expected_version,
        )
