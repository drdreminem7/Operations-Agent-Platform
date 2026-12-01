import pytest

from ai_ops.domain.policy import PolicyOutcome, PolicyRule
from ai_ops.simulator.scenarios import build_bad_deployment_environment
from ai_ops.tools.base import PermissionLevel, ToolMetadata
from ai_ops.tools.bootstrap import build_tool_executor
from ai_ops.tools.implementations.remediation import RollbackDeployment, RollbackInput
from ai_ops.tools.policy import PolicyEngine


@pytest.mark.parametrize("allow_low_risk_writes", [False, True])
def test_admin_is_forbidden_even_with_approval_metadata(
    allow_low_risk_writes: bool,
) -> None:
    metadata = ToolMetadata(
        name="admin_tool",
        description="Forbidden tool",
        permission_level=PermissionLevel.ADMIN,
        side_effects=True,
        approval_required=True,
    )
    decision = PolicyEngine(allow_low_risk_writes=allow_low_risk_writes).evaluate(
        metadata
    )
    assert decision.outcome == PolicyOutcome.DENY
    assert decision.rule == PolicyRule.ADMIN_FORBIDDEN


async def test_low_risk_restart_requires_server_opt_in() -> None:
    arguments: dict[str, object] = {"service_name": "checkout-api"}
    blocked = await build_tool_executor().execute("restart_service", arguments)
    assert blocked.policy_decision is not None
    assert blocked.policy_decision.rule == PolicyRule.LOW_RISK_DISABLED
    assert blocked.output is None

    enabled = build_tool_executor(allow_low_risk_writes=True)
    for count in (1, 2):
        result = await enabled.execute("restart_service", arguments)
        assert result.output == {"service_name": "checkout-api", "restart_count": count}
    blocked_rollback = await enabled.execute(
        "rollback_deployment", {**arguments, "target_version": "v41"}
    )
    assert blocked_rollback.policy_decision is not None
    assert blocked_rollback.policy_decision.outcome == PolicyOutcome.REQUIRE_APPROVAL
    assert blocked_rollback.output is None


async def test_execution_rechecks_incident_scope() -> None:
    result = await build_tool_executor().execute(
        "get_service_health",
        {"service_name": "payment-service"},
        incident_service="checkout-api",
    )
    assert result.policy_decision is not None
    assert result.policy_decision.rule == PolicyRule.SERVICE_SCOPE
    assert result.output is None


async def test_rollback_implementation_changes_only_target_service() -> None:
    environment = build_bad_deployment_environment()
    other = await environment.get_service("payment-service")
    result = await RollbackDeployment(environment).execute(
        RollbackInput(service_name="checkout-api", target_version="v41")
    )
    assert result.active_version == "v41"
    assert {
        item.version: item.status
        for item in (await environment.get_service("checkout-api")).deployments
    } == {"v42": "superseded", "v41": "active"}
    assert await environment.get_service("payment-service") == other
