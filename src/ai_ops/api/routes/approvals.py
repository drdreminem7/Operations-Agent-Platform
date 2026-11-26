from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException

from ai_ops.agent.engine import AgentEngine, RunConflictError, RunNotFoundError
from ai_ops.api.routes.runs import Providers
from ai_ops.api.routes.tools import Executor, Session
from ai_ops.api.schemas.approvals import ApprovalResponse
from ai_ops.domain.approvals import ApprovalStatus
from ai_ops.persistence.repositories.approvals import ApprovalRepository

router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.get("/pending")
async def list_pending_approvals(session: Session) -> list[ApprovalResponse]:
    approvals = await ApprovalRepository(session).pending(datetime.now(UTC))
    return [ApprovalResponse.model_validate(approval) for approval in approvals]


@router.get("/{approval_id}")
async def get_approval(approval_id: UUID, session: Session) -> ApprovalResponse:
    approval = await ApprovalRepository(session).get(approval_id)
    if approval is None:
        raise HTTPException(status_code=404, detail="Approval request not found")
    return ApprovalResponse.model_validate(approval)


async def decide(
    approval_id: UUID,
    decision: Literal[ApprovalStatus.APPROVED, ApprovalStatus.DENIED],
    session: Session,
    executor: Executor,
    providers: Providers,
) -> ApprovalResponse:
    try:
        approval = await AgentEngine(session, executor, providers).decide_approval(
            approval_id, decision
        )
    except RunNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except RunConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return ApprovalResponse.model_validate(approval)


@router.post("/{approval_id}/approve")
async def approve(
    approval_id: UUID, session: Session, executor: Executor, providers: Providers
) -> ApprovalResponse:
    return await decide(
        approval_id, ApprovalStatus.APPROVED, session, executor, providers
    )


@router.post("/{approval_id}/deny")
async def deny(
    approval_id: UUID, session: Session, executor: Executor, providers: Providers
) -> ApprovalResponse:
    return await decide(
        approval_id, ApprovalStatus.DENIED, session, executor, providers
    )
