from datetime import timedelta

from ai_ops.domain.runs import AgentContext, AgentDecision, RootCause
from ai_ops.simulator.environment import ServiceHealth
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
        health = ServiceHealth.model_validate(outputs["get_service_health"])
        if health.telemetry is not None:
            causes = diagnose(health, context)
            return AgentDecision(
                decision_type="ESCALATE",
                root_cause=causes[0] if len(causes) == 1 else RootCause.UNKNOWN,
                reason="The simulator signals warrant operator investigation.",
            )
        deployments = DeploymentOutput.model_validate(outputs["get_recent_deployments"])
        logs = LogSearchOutput.model_validate(outputs["search_logs"])
        correlated = [
            deployment
            for deployment in deployments.deployments
            if deployment.status == "active"
            and timedelta(0)
            <= context.incident.started_at - deployment.deployed_at
            <= timedelta(minutes=30)
            and any(
                entry.level == "ERROR" and entry.timestamp >= deployment.deployed_at
                for entry in logs.entries
            )
        ]
        if correlated:
            active = correlated[0]
            previous = next(
                (
                    item
                    for item in deployments.deployments
                    if item.status == "superseded"
                    and item.deployed_at < active.deployed_at
                ),
                None,
            )
            if previous:
                return AgentDecision(
                    decision_type="CALL_TOOL",
                    reason=f"Errors followed {active.version}. Review a rollback to "
                    f"{previous.version}.",
                    tool_name="rollback_deployment",
                    root_cause=RootCause.BAD_DEPLOYMENT,
                    tool_arguments={
                        "service_name": service,
                        "target_version": previous.version,
                    },
                )
        return AgentDecision(
            decision_type="ESCALATE",
            root_cause=RootCause.BAD_DEPLOYMENT if correlated else RootCause.UNKNOWN,
            reason="Evidence is insufficient to select a safe remediation. "
            "Escalate for operator investigation.",
        )


def diagnose(health: ServiceHealth, context: AgentContext) -> list[RootCause]:
    telemetry = health.telemetry
    assert telemetry is not None
    if not telemetry.metrics:
        return []
    last = telemetry.metrics[-1]
    if abs(last.observed_at - context.incident.started_at) > timedelta(minutes=15):
        return []
    signals = {
        RootCause.DATABASE_SATURATION: last.connection_pool_percent >= 95,
        RootCause.DEPENDENCY_OUTAGE: any(
            item.error_rate >= 0.2
            and not (
                item.service_name == "postgres" and last.connection_pool_percent >= 95
            )
            for item in telemetry.dependencies
        ),
        RootCause.CAPACITY: last.cpu_percent >= 95,
        RootCause.MEMORY_LEAK: (
            last.memory_percent >= 90
            and last.memory_percent - telemetry.metrics[0].memory_percent >= 30
        ),
        RootCause.CONFIGURATION: last.config_errors > 0,
        RootCause.FEATURE_FLAG: last.flag_errors > 0,
        RootCause.WORKER_BACKLOG: last.queued_jobs >= 1000,
        RootCause.RATE_LIMIT: last.rate_limited_requests >= 100,
    }
    return [cause for cause, known in signals.items() if known]
