from pydantic import BaseModel, Field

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
        idempotency_policy="UNSPECIFIED",
    )
    input_model = ServiceInput
    output_model = RestartOutput

    def __init__(self, environment: SimulatorEnvironment) -> None:
        self.environment = environment

    async def execute(self, arguments: BaseModel) -> RestartOutput:
        data = ServiceInput.model_validate(arguments)
        count = self.environment.restart_service(data.service_name)
        return RestartOutput(service_name=data.service_name, restart_count=count)


class RollbackDeployment(Tool):
    metadata = ToolMetadata(
        name="rollback_deployment",
        description="Propose switching to a superseded simulator deployment.",
        permission_level=PermissionLevel.WRITE_HIGH_RISK,
        side_effects=True,
        approval_required=True,
        idempotency_policy="UNSPECIFIED",
    )
    input_model = RollbackInput
    output_model = RollbackOutput

    def __init__(self, environment: SimulatorEnvironment) -> None:
        self.environment = environment

    def approval_version(self, arguments: BaseModel) -> str:
        data = RollbackInput.model_validate(arguments)
        return self.environment.rollback_version(data.service_name, data.target_version)

    async def execute(self, arguments: BaseModel) -> RollbackOutput:
        data = RollbackInput.model_validate(arguments)
        self.environment.rollback_deployment(data.service_name, data.target_version)
        return RollbackOutput(
            service_name=data.service_name, active_version=data.target_version
        )
