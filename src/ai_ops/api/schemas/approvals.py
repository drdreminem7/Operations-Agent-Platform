from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from ai_ops.domain.approvals import ApprovalStatus


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    request_step_id: UUID
    tool_name: str
    arguments_json: dict[str, object]
    action_hash: str
    status: ApprovalStatus
    requested_at: datetime
    expires_at: datetime
    decided_at: datetime | None
    consumed_at: datetime | None
