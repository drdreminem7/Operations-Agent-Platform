from datetime import timedelta

from ai_ops.domain.runs import AgentContext, AgentDecision
from ai_ops.tools.implementations.operations import DeploymentOutput, LogSearchOutput


class DeterministicDecisionProvider:
    def decide(self, context: AgentContext) -> AgentDecision:
        outputs = {
            item.tool_name: item.output
            for item in context.evidence
            if item.status == "SUCCEEDED"
        }
        service = context.incident.service
        if "get_service_health" not in outputs:
            return AgentDecision(
                decision_type="CALL_TOOL",
                reason="Inspect service health before selecting further evidence",
                tool_name="get_service_health",
                tool_arguments={"service_name": service},
            )
        if "get_recent_deployments" not in outputs:
            return AgentDecision(
                decision_type="CALL_TOOL",
                reason="Check whether a deployment preceded the incident",
                tool_name="get_recent_deployments",
                tool_arguments={"service_name": service, "limit": 5},
            )
        if "search_logs" not in outputs:
            return AgentDecision(
                decision_type="CALL_TOOL",
                reason="Inspect logs around the reported incident start",
                tool_name="search_logs",
                tool_arguments={
                    "service_name": service,
                    "query": "",
                    "start_time": (
                        context.incident.started_at - timedelta(minutes=10)
                    ).isoformat(),
                    "end_time": (
                        context.incident.started_at + timedelta(minutes=10)
                    ).isoformat(),
                    "limit": 50,
                },
            )
        deployments = DeploymentOutput.model_validate(outputs["get_recent_deployments"])
        logs = LogSearchOutput.model_validate(outputs["search_logs"])
        correlated = [
            deployment
            for deployment in deployments.deployments
            if timedelta(0)
            <= context.incident.started_at - deployment.deployed_at
            <= timedelta(minutes=30)
            and any(
                entry.level == "ERROR" and entry.timestamp >= deployment.deployed_at
                for entry in logs.entries
            )
        ]
        reason = (
            f"Deployment {correlated[0].version} preceded the incident "
            "within 30 minutes "
            "and error logs followed it. Recommend operator review of a rollback; "
            "no remediation has been executed."
            if correlated
            else "Evidence is insufficient to select a safe remediation. "
            "Escalate for operator investigation."
        )
        return AgentDecision(
            decision_type="ESCALATE",
            reason=reason,
        )
