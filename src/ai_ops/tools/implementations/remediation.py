from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.simulator.environment import SimulatorEnvironment
from ai_ops.tools.base import PermissionLevel, Tool, ToolMetadata
from ai_ops.tools.implementations.operations import ServiceInput


class RestartOutput(BaseModel):
    service_name: str
    restart_count: int = Field(ge=1)


class RollbackInput(ServiceInput):
    target_version: str = Field(min_length=1, max_length=64)


class RollbackOutput(BaseModel):
    service_name: str
    active_version: str


class RestartService(Tool):
    metadata = ToolMetadata(
        name="restart_service",
        description="Record a simulator-only service restart.",
        permission_level=PermissionLevel.WRITE_LOW_RISK,
        side_effects=True,
        retry_policy="WRITE_NON_IDEMPOTENT",
        idempotency_policy="UNSPECIFIED",
    )
    input_model = ServiceInput
    output_model = RestartOutput

    def __init__(self, environment: SimulatorEnvironment) -> None:
        self.environment = environment

    async def execute(
        self, arguments: BaseModel, *, session: AsyncSession | None = None
    ) -> RestartOutput:
        data = ServiceInput.model_validate(arguments)
        count = await self.environment.restart_service(data.service_name, session)
        return RestartOutput(service_name=data.service_name, restart_count=count)

    async def execute_in_transaction(
        self,
        arguments: BaseModel,
        session: AsyncSession,
        expected_version: str | None = None,
    ) -> RestartOutput:
        return await self.execute(arguments, session=session)


class RollbackDeployment(Tool):
    metadata = ToolMetadata(
        name="rollback_deployment",
        description="Propose switching to a superseded simulator deployment.",
        permission_level=PermissionLevel.WRITE_HIGH_RISK,
        side_effects=True,
        approval_required=True,
        retry_policy="WRITE_IDEMPOTENT",
        idempotency_policy="DURABLE_ACTION",
    )
    input_model = RollbackInput
    output_model = RollbackOutput

    def __init__(self, environment: SimulatorEnvironment) -> None:
        self.environment = environment

    async def approval_version(
        self, arguments: BaseModel, session: AsyncSession | None = None
    ) -> str:
        data = RollbackInput.model_validate(arguments)
        return await self.environment.rollback_version(
            data.service_name, data.target_version, session
        )

    async def execute(
        self,
        arguments: BaseModel,
        *,
        session: AsyncSession | None = None,
        expected_version: str | None = None,
    ) -> RollbackOutput:
        data = RollbackInput.model_validate(arguments)
        await self.environment.rollback_deployment(
            data.service_name,
            data.target_version,
            session,
            expected_version=expected_version,
        )
        return RollbackOutput(
            service_name=data.service_name, active_version=data.target_version
        )

    async def execute_in_transaction(
        self,
        arguments: BaseModel,
        session: AsyncSession,
        expected_version: str | None = None,
    ) -> RollbackOutput:
        return await self.execute(
            arguments, session=session, expected_version=expected_version
        )
