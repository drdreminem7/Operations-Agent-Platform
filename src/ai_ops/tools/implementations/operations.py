from typing import Annotated, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.simulator.environment import (
    Deployment,
    LogEntry,
    ServiceHealth,
    SimulatorEnvironment,
)
from ai_ops.tools.base import Tool, ToolMetadata

ServiceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class ServiceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    service_name: ServiceName


class LogSearchInput(ServiceInput):
    model_config = ConfigDict(extra="forbid", strict=False)

    query: str = Field(default="", max_length=500)
    start_time: AwareDatetime
    end_time: AwareDatetime
    limit: int = Field(default=50, ge=1, le=200, strict=True)

    @model_validator(mode="after")
    def validate_time_range(self) -> Self:
        if self.end_time < self.start_time:
            raise ValueError("end_time must not precede start_time")
        return self


class DeploymentInput(ServiceInput):
    limit: int = Field(default=5, ge=1, le=50)


class LogSearchOutput(BaseModel):
    service_name: str
    entries: list[LogEntry]
    count: int = Field(ge=0)
    truncated: bool


class DeploymentOutput(BaseModel):
    service_name: str
    deployments: list[Deployment]


class GetServiceHealth(Tool):
    metadata = ToolMetadata(
        name="get_service_health",
        description="Read the service's current simulated health.",
        retry_policy="READ_ONLY_IDEMPOTENT",
    )
    input_model = ServiceInput
    output_model = ServiceHealth

    def __init__(self, environment: SimulatorEnvironment) -> None:
        self.environment = environment

    async def execute(
        self, arguments: BaseModel, *, session: AsyncSession | None = None
    ) -> object:
        data = ServiceInput.model_validate(arguments)
        return (await self.environment.get_service(data.service_name, session)).health

    async def execute_in_transaction(
        self,
        arguments: BaseModel,
        session: AsyncSession,
        expected_version: str | None = None,
    ) -> object:
        return await self.execute(arguments, session=session)


class SearchLogs(Tool):
    metadata = ToolMetadata(
        name="search_logs",
        description=(
            "Search simulated logs by case-insensitive literal message substring "
            "within an inclusive UTC time range; newest entries first."
        ),
        retry_policy="READ_ONLY_IDEMPOTENT",
    )
    input_model = LogSearchInput
    output_model = LogSearchOutput

    def __init__(self, environment: SimulatorEnvironment) -> None:
        self.environment = environment

    async def execute(
        self, arguments: BaseModel, *, session: AsyncSession | None = None
    ) -> object:
        data = LogSearchInput.model_validate(arguments)
        service = await self.environment.get_service(data.service_name, session)
        matches = sorted(
            (
                entry
                for entry in service.logs
                if data.start_time <= entry.timestamp <= data.end_time
                and data.query.casefold() in entry.message.casefold()
            ),
            key=lambda entry: entry.timestamp,
            reverse=True,
        )
        entries = matches[: data.limit]
        return LogSearchOutput(
            service_name=data.service_name,
            entries=entries,
            count=len(entries),
            truncated=len(matches) > len(entries),
        )

    async def execute_in_transaction(
        self,
        arguments: BaseModel,
        session: AsyncSession,
        expected_version: str | None = None,
    ) -> object:
        return await self.execute(arguments, session=session)


class GetRecentDeployments(Tool):
    metadata = ToolMetadata(
        name="get_recent_deployments",
        description="Read simulated deployments, newest first, with a bounded limit.",
        retry_policy="READ_ONLY_IDEMPOTENT",
    )
    input_model = DeploymentInput
    output_model = DeploymentOutput

    def __init__(self, environment: SimulatorEnvironment) -> None:
        self.environment = environment

    async def execute(
        self, arguments: BaseModel, *, session: AsyncSession | None = None
    ) -> object:
        data = DeploymentInput.model_validate(arguments)
        deployments = sorted(
            (
                await self.environment.get_service(data.service_name, session)
            ).deployments,
            key=lambda deployment: deployment.deployed_at,
            reverse=True,
        )
        return DeploymentOutput(
            service_name=data.service_name, deployments=deployments[: data.limit]
        )

    async def execute_in_transaction(
        self,
        arguments: BaseModel,
        session: AsyncSession,
        expected_version: str | None = None,
    ) -> object:
        return await self.execute(arguments, session=session)
