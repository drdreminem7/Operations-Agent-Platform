from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.persistence.models import ToolExecution
from ai_ops.tools.base import ToolResult


class ToolExecutionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record(
        self,
        arguments: dict[str, object],
        result: ToolResult,
        run_id: UUID | None = None,
        step_id: UUID | None = None,
    ) -> None:
        self.session.add(
            ToolExecution(
                id=result.execution_id,
                tool_name=result.tool_name,
                status=result.status,
                arguments_json=arguments,
                result_json=result.model_dump(mode="json"),
                started_at=result.started_at,
                finished_at=result.finished_at,
                run_id=run_id,
                step_id=step_id,
            )
        )
        await self.session.flush()

    async def get(self, execution_id: UUID) -> ToolResult | None:
        execution = await self.session.get(ToolExecution, execution_id)
        if execution is None:
            return None
        return ToolResult.model_validate(execution.result_json)
