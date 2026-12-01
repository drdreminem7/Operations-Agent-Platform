from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.domain.runs import AgentContext, IncidentSnapshot
from ai_ops.persistence.models import AgentRun, RunStep
from ai_ops.tools.base import ToolResult


class RunRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, run_id: UUID, lock: bool = False) -> AgentRun | None:
        query = select(AgentRun).where(AgentRun.id == run_id)
        if lock:
            query = query.with_for_update(key_share=True)
        return await self.session.scalar(query)

    async def steps(self, run_id: UUID) -> list[RunStep]:
        return list(
            await self.session.scalars(
                select(RunStep)
                .where(RunStep.run_id == run_id)
                .order_by(RunStep.sequence_number)
            )
        )

    async def context(self, run: AgentRun) -> AgentContext:
        payloads = await self.session.scalars(
            select(RunStep.payload_json)
            .where(
                RunStep.run_id == run.id,
                RunStep.step_type.in_(("TOOL_EXECUTED", "RECOVERY_CHECKED")),
            )
            .order_by(RunStep.sequence_number)
        )
        return AgentContext(
            incident=IncidentSnapshot.model_validate(run.incident_snapshot_json),
            evidence=[
                ToolResult.model_validate(payload["tool_result"])
                for payload in payloads
            ],
        )
