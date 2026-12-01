from ai_ops.domain.policy import PolicyDecision, PolicyOutcome, PolicyRule
from ai_ops.telemetry import event, span
from ai_ops.tools.base import PermissionLevel, ToolMetadata


class PolicyEngine:
    def __init__(self, *, allow_low_risk_writes: bool = False) -> None:
        self.allow_low_risk_writes = allow_low_risk_writes

    def evaluate(
        self,
        metadata: ToolMetadata | None,
        *,
        service: str | None = None,
        arguments: dict[str, object] | None = None,
    ) -> PolicyDecision:
        with span("policy.evaluate") as operation:
            decision = self._evaluate(metadata, service, arguments)
            operation.set_attribute("policy.outcome", decision.outcome)
            operation.set_attribute("policy.rule", decision.rule)
            if metadata is not None:
                operation.set_attribute("tool.name", metadata.name)
            event(
                "policy.evaluated",
                tool_name=metadata.name if metadata else None,
                status=decision.outcome,
                error_code=decision.rule,
            )
            return decision

    def _evaluate(
        self,
        metadata: ToolMetadata | None,
        service: str | None,
        arguments: dict[str, object] | None,
    ) -> PolicyDecision:
        if metadata is None:
            return PolicyDecision(
                outcome=PolicyOutcome.DENY,
                rule=PolicyRule.UNKNOWN_TOOL,
                reason="Tool is not registered",
            )
        permission = metadata.permission_level
        if permission == PermissionLevel.ADMIN:
            return PolicyDecision(
                outcome=PolicyOutcome.DENY,
                rule=PolicyRule.ADMIN_FORBIDDEN,
                reason="Admin tools are forbidden",
            )
        is_write = permission in (
            PermissionLevel.WRITE_LOW_RISK,
            PermissionLevel.WRITE_HIGH_RISK,
        )
        if metadata.side_effects != is_write:
            return PolicyDecision(
                outcome=PolicyOutcome.DENY,
                rule=PolicyRule.INCONSISTENT_METADATA,
                reason="Tool permission and side effect declaration disagree",
            )
        if service is not None and (
            arguments is None or arguments.get("service_name") != service
        ):
            return PolicyDecision(
                outcome=PolicyOutcome.DENY,
                rule=PolicyRule.SERVICE_SCOPE,
                reason="Action targets a service outside the incident scope",
            )
        if metadata.approval_required or permission == PermissionLevel.WRITE_HIGH_RISK:
            return PolicyDecision(
                outcome=PolicyOutcome.REQUIRE_APPROVAL,
                rule=PolicyRule.APPROVAL_REQUIRED,
                reason="Tool requires human approval",
            )
        if permission == PermissionLevel.READ:
            return PolicyDecision(
                outcome=PolicyOutcome.ALLOW,
                rule=PolicyRule.READ_ONLY,
                reason="Tool reads simulator data",
            )
        if self.allow_low_risk_writes:
            return PolicyDecision(
                outcome=PolicyOutcome.ALLOW,
                rule=PolicyRule.LOW_RISK_ENABLED,
                reason="Low-risk simulator writes are enabled",
            )
        return PolicyDecision(
            outcome=PolicyOutcome.DENY,
            rule=PolicyRule.LOW_RISK_DISABLED,
            reason="Low-risk simulator writes are disabled",
        )
