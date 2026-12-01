from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ai_ops.simulator.catalog import Scenario, build_scenario
from ai_ops.simulator.environment import SimulatorEnvironment
from ai_ops.tools.executor import ToolExecutor
from ai_ops.tools.implementations.operations import (
    GetRecentDeployments,
    GetServiceHealth,
    SearchLogs,
)
from ai_ops.tools.implementations.remediation import RestartService, RollbackDeployment
from ai_ops.tools.policy import PolicyEngine
from ai_ops.tools.registry import ToolRegistry


def build_tool_executor(
    *,
    allow_low_risk_writes: bool = False,
    sessions: async_sessionmaker[AsyncSession] | None = None,
    environment: SimulatorEnvironment | None = None,
    scenario: Scenario = Scenario.BAD_DEPLOYMENT,
) -> ToolExecutor:
    environment = environment or build_scenario(scenario, sessions)
    registry = ToolRegistry()
    for tool in (
        GetServiceHealth(environment),
        SearchLogs(environment),
        GetRecentDeployments(environment),
        RestartService(environment),
        RollbackDeployment(environment),
    ):
        registry.register(tool)
    return ToolExecutor(
        registry, PolicyEngine(allow_low_risk_writes=allow_low_risk_writes)
    )
