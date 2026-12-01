from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.domain.budgets import RunBudget
from ai_ops.domain.executions import ActionStatus, action_id
from ai_ops.domain.runs import AgentDecision, RunState
from ai_ops.models.base import ModelCallResult
from ai_ops.persistence.models import ActionExecution, AgentRun, ModelCall
from ai_ops.tools.registry import ToolRegistry


def stored_budget(run: AgentRun) -> RunBudget:
    return RunBudget.model_validate(run.budget_json or {})


async def exhausted(
    session: AsyncSession, run: AgentRun, state: RunState, *, verify_tool: bool = False
) -> str | None:
    budget = stored_budget(run)
    uses_tool = state == RunState.EXECUTING or verify_tool
    if uses_tool:
        reserved = await session.get(
            ActionExecution, action_id(run.id, run.sequence_number + 1)
        )
        if reserved is not None and reserved.status in {
            ActionStatus.SUCCEEDED,
            ActionStatus.FAILED,
            ActionStatus.IN_DOUBT,
        }:
            return None
    if datetime.now(UTC) >= budget.deadline(run.created_at):
        return "Elapsed time budget exhausted"
    if uses_tool:
        attempts = await session.scalar(
            select(func.sum(ActionExecution.attempts)).where(
                ActionExecution.run_id == run.id
            )
        )
        if (attempts or 0) >= budget.max_tool_calls:
            return "Tool call budget exhausted"
    if state == RunState.PLAN:
        return await model_limit(session, run)
    return None


async def model_limit(
    session: AsyncSession, run: AgentRun, extra: ModelCallResult | None = None
) -> str | None:
    budget = stored_budget(run)
    rows = (
        await session.execute(
            select(
                ModelCall.input_tokens,
                ModelCall.output_tokens,
                ModelCall.estimated_cost_usd,
            ).where(ModelCall.run_id == run.id)
        )
    ).all()
    calls = [(inputs, outputs, estimated) for inputs, outputs, estimated in rows]
    if extra:
        calls = [
            *calls,
            (
                extra.usage.input_tokens,
                extra.usage.output_tokens,
                extra.estimated_cost_usd,
            ),
        ]
    if len(calls) >= budget.max_model_calls:
        return "Model call budget exhausted"
    cap = budget.max_estimated_cost_usd
    if cap is None:
        return None
    cost = 0.0
    for input_count, output_count, estimated in calls:
        if estimated is not None:
            cost += estimated
        elif (
            run.routing_json is not None or input_count is None or output_count is None
        ):
            return "Estimated model cost unavailable"
        else:
            cost += (
                input_count * budget.input_cost_per_million
                + output_count * budget.output_cost_per_million
            ) / 1_000_000
    return "Estimated model cost budget exhausted" if cost >= cap else None


async def repeated(
    session: AsyncSession,
    run: AgentRun,
    registry: ToolRegistry,
    decision: AgentDecision,
) -> bool:
    if decision.tool_name is None or decision.tool_arguments is None:
        return False
    tool = registry.get(decision.tool_name)
    args = tool.validate_input(decision.tool_arguments).model_dump(mode="json")
    prior = await session.scalars(
        select(ActionExecution.arguments_json).where(
            ActionExecution.run_id == run.id,
            ActionExecution.tool_name == decision.tool_name,
        )
    )
    count = sum(
        tool.validate_input(arguments).model_dump(mode="json") == args
        for arguments in prior
    )
    return count >= stored_budget(run).max_repeated_actions
