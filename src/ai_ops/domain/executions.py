from enum import StrEnum
from uuid import NAMESPACE_URL, UUID, uuid5


class RetryPolicy(StrEnum):
    READ_ONLY_IDEMPOTENT = "READ_ONLY_IDEMPOTENT"
    WRITE_IDEMPOTENT = "WRITE_IDEMPOTENT"
    WRITE_NON_IDEMPOTENT = "WRITE_NON_IDEMPOTENT"
    NO_RETRY = "NO_RETRY"

    @property
    def can_retry(self) -> bool:
        return self in {self.READ_ONLY_IDEMPOTENT, self.WRITE_IDEMPOTENT}


class ActionStatus(StrEnum):
    STARTED = "STARTED"
    RETRYABLE = "RETRYABLE"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    IN_DOUBT = "IN_DOUBT"


def action_id(run_id: UUID, step_number: int) -> UUID:
    return uuid5(NAMESPACE_URL, f"ai-ops/run/{run_id}/steps/{step_number}/action")
