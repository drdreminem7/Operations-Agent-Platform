from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.domain.approvals import ApprovalStatus
from ai_ops.domain.runs import RunState
from ai_ops.persistence.models import AgentRun, ApprovalRequest


class ApprovalRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, approval_id: UUID) -> ApprovalRequest | None:
        return await self.session.get(ApprovalRequest, approval_id)

    async def run_id(self, approval_id: UUID) -> UUID | None:
        return await self.session.scalar(
            select(ApprovalRequest.run_id).where(ApprovalRequest.id == approval_id)
        )

    async def open_for_run(self, run_id: UUID) -> ApprovalRequest | None:
        return await self.session.scalar(
            select(ApprovalRequest).where(
                ApprovalRequest.run_id == run_id,
                ApprovalRequest.status.in_(
                    (ApprovalStatus.PENDING, ApprovalStatus.APPROVED)
                ),
            )
        )

    async def pending(self, now: datetime) -> list[ApprovalRequest]:
        return list(
            await self.session.scalars(
                select(ApprovalRequest)
                .join(AgentRun, AgentRun.id == ApprovalRequest.run_id)
                .where(
                    ApprovalRequest.status == ApprovalStatus.PENDING,
                    ApprovalRequest.expires_at > now,
                    AgentRun.current_state == RunState.AWAITING_APPROVAL,
                )
                .order_by(ApprovalRequest.requested_at, ApprovalRequest.id)
            )
        )
