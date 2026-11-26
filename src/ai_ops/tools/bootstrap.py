from ai_ops.simulator.scenarios import build_bad_deployment_environment
from ai_ops.tools.executor import ToolExecutor
from ai_ops.tools.implementations.operations import (
    GetRecentDeployments,
    GetServiceHealth,
    SearchLogs,
)
from ai_ops.tools.implementations.remediation import RestartService, RollbackDeployment
from ai_ops.tools.policy import PolicyEngine
from ai_ops.tools.registry import ToolRegistry


def build_tool_executor(*, allow_low_risk_writes: bool = False) -> ToolExecutor:
    environment = build_bad_deployment_environment()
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
