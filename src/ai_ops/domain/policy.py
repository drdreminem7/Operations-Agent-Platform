from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class PolicyOutcome(StrEnum):
    ALLOW = "ALLOW"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    DENY = "DENY"


class PolicyRule(StrEnum):
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    SERVICE_SCOPE = "SERVICE_SCOPE"
    ADMIN_FORBIDDEN = "ADMIN_FORBIDDEN"
    INCONSISTENT_METADATA = "INCONSISTENT_METADATA"
    LOW_RISK_DISABLED = "LOW_RISK_DISABLED"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    READ_ONLY = "READ_ONLY"
    LOW_RISK_ENABLED = "LOW_RISK_ENABLED"


class PolicyDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: PolicyOutcome
    rule: PolicyRule
    reason: str
