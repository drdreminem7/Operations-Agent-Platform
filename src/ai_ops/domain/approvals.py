import json
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from hashlib import sha256
from hmac import compare_digest
from uuid import UUID


class ApprovalStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    DENIED = "DENIED"
    EXPIRED = "EXPIRED"
    INVALIDATED = "INVALIDATED"
    CONSUMED = "CONSUMED"


def action_hash(
    run_id: UUID,
    tool_name: str,
    arguments: dict[str, object],
    requested_at: datetime,
    expires_at: datetime,
    environment_version: str | None,
) -> str:
    payload = {
        "run_id": str(run_id),
        "tool_name": tool_name,
        "arguments": arguments,
        "requested_at": requested_at.astimezone(UTC).isoformat(),
        "expires_at": expires_at.astimezone(UTC).isoformat(),
        "environment_version": environment_version,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class ApprovalGrant:
    run_id: UUID
    requested_at: datetime
    expires_at: datetime
    environment_version: str | None
    action_hash: str

    def matches(
        self, run_id: UUID, tool_name: str, arguments: dict[str, object]
    ) -> bool:
        return self.run_id == run_id and compare_digest(
            self.action_hash,
            action_hash(
                run_id,
                tool_name,
                arguments,
                self.requested_at,
                self.expires_at,
                self.environment_version,
            ),
        )
