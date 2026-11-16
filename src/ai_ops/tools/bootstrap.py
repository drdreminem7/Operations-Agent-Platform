from ai_ops.simulator.scenarios import build_bad_deployment_environment
from ai_ops.tools.executor import ToolExecutor
from ai_ops.tools.implementations.operations import (
    GetRecentDeployments,
    GetServiceHealth,
    SearchLogs,
)
from ai_ops.tools.registry import ToolRegistry


def build_tool_executor() -> ToolExecutor:
    environment = build_bad_deployment_environment()
    registry = ToolRegistry()
    for tool in (
        GetServiceHealth(environment),
        SearchLogs(environment),
        GetRecentDeployments(environment),
    ):
        registry.register(tool)
    return ToolExecutor(registry)
