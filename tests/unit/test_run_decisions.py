from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from ai_ops.agent.decisions import DeterministicDecisionProvider
from ai_ops.domain.runs import AgentContext, AgentDecision, IncidentSnapshot
from ai_ops.tools.bootstrap import build_tool_executor


def context() -> AgentContext:
    return AgentContext(
        incident=IncidentSnapshot(
            title="Latency",
            service="checkout-api",
            severity="SEV2",
            description="Latency after deployment",
            started_at=datetime(2026, 11, 12, 8, tzinfo=UTC),
        ),
        evidence=[],
    )


async def test_provider_collects_evidence_and_proposes_review_without_execution() -> (
    None
):
    investigation = context()
    provider = DeterministicDecisionProvider()
    executor = build_tool_executor()
    for tool in ("get_service_health", "get_recent_deployments", "search_logs"):
        decision = provider.decide(investigation)
        assert decision.decision_type == "CALL_TOOL"
        assert decision.tool_name == tool
        assert decision.tool_arguments is not None
        investigation.evidence.append(
            await executor.execute(tool, decision.tool_arguments)
        )
    final = provider.decide(investigation)
    assert final.decision_type == "CALL_TOOL"
    assert "v42" in final.reason
    assert "rollback" in final.reason
    assert final.tool_name == "rollback_deployment"
    assert final.tool_arguments == {
        "service_name": "checkout-api",
        "target_version": "v41",
    }
    assert len(investigation.evidence) == 3


async def test_unrelated_deployment_does_not_get_a_rollback_recommendation() -> None:
    investigation = context()
    investigation.incident = investigation.incident.model_copy(
        update={"started_at": datetime(2026, 11, 13, 8, tzinfo=UTC)}
    )
    provider = DeterministicDecisionProvider()
    executor = build_tool_executor()
    for _ in range(3):
        decision = provider.decide(investigation)
        assert decision.tool_name is not None and decision.tool_arguments is not None
        investigation.evidence.append(
            await executor.execute(decision.tool_name, decision.tool_arguments)
        )
    assert "insufficient" in provider.decide(investigation).reason


@pytest.mark.parametrize(
    "payload",
    [
        {"decision_type": "CALL_TOOL", "reason": "Missing tool"},
        {"decision_type": "ESCALATE", "reason": "Bad", "tool_name": "restart"},
        {"decision_type": "INVENT_STATE", "reason": "Invalid enum"},
    ],
)
def test_decision_contract_rejects_inconsistent_actions(
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        AgentDecision.model_validate(payload)
