import json
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ai_ops.domain.approvals import ApprovalGrant
from ai_ops.domain.executions import ActionStatus, RetryPolicy, action_id
from ai_ops.persistence.models import ActionExecution
from ai_ops.tools.base import ToolErrorCode, ToolFailure, ToolResult
from ai_ops.tools.executor import ToolExecutor

MAX_ATTEMPTS = 3
FINAL_STATES = {ActionStatus.SUCCEEDED, ActionStatus.FAILED, ActionStatus.IN_DOUBT}


class ActionConflictError(ValueError):
    pass


class ActionRetryableError(RuntimeError):
    pass


class ActionDispatcher:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], executor: ToolExecutor
    ) -> None:
        self.sessions = sessions
        self.executor = executor

    async def dispatch(
        self,
        run_id: UUID,
        step_number: int,
        tool_name: str,
        arguments: dict[str, object],
        *,
        incident_service: str,
        approval: ApprovalGrant | None = None,
    ) -> ToolResult:
        execution_id = action_id(run_id, step_number)
        tool = self.executor.registry.find(tool_name)
        policy = (
            RetryPolicy(tool.metadata.retry_policy) if tool else RetryPolicy.NO_RETRY
        )
        approval_hash = approval.action_hash if approval else None
        async with self.sessions.begin() as session:
            action = await session.get(
                ActionExecution, execution_id, with_for_update=True
            )
            if action is None:
                action = ActionExecution(
                    id=execution_id,
                    run_id=run_id,
                    step_number=step_number,
                    tool_name=tool_name,
                    arguments_json=arguments,
                    approval_hash=approval_hash,
                    retry_policy=policy,
                    status=ActionStatus.STARTED,
                    attempts=1,
                )
                session.add(action)
            else:
                if (
                    action.tool_name != tool_name
                    or json.dumps(action.arguments_json, sort_keys=True)
                    != json.dumps(arguments, sort_keys=True)
                    or action.approval_hash != approval_hash
                ):
                    raise ActionConflictError(
                        "Stored execution does not match pending action"
                    )
                if action.status in FINAL_STATES:
                    result = ToolResult.model_validate(action.result_json)
                    if (
                        result.execution_id != execution_id
                        or result.tool_name != tool_name
                    ):
                        raise ActionConflictError(
                            "Saved tool result does not match the action"
                        )
                    return result
                if (
                    not policy.can_retry
                    or not RetryPolicy(action.retry_policy).can_retry
                ):
                    return self._stop(
                        action,
                        ActionStatus.IN_DOUBT,
                        ToolErrorCode.EXECUTION_IN_DOUBT,
                        "Previous attempt was interrupted. Tool replay is prohibited.",
                    )
                if action.attempts >= MAX_ATTEMPTS:
                    return self._stop(
                        action,
                        ActionStatus.FAILED,
                        ToolErrorCode.RETRY_EXHAUSTED,
                        "Execution attempt limit exhausted",
                    )
                action.status = ActionStatus.STARTED
                action.result_json = None
                action.attempts += 1

        async with self.sessions.begin() as session:
            action = await session.get(
                ActionExecution, execution_id, with_for_update=True
            )
            assert action is not None and action.status == ActionStatus.STARTED
            result = await self.executor.execute(
                tool_name,
                arguments,
                run_id=run_id,
                incident_service=incident_service,
                approval=approval,
                session=session,
            )
            result = result.model_copy(update={"execution_id": execution_id})
            retryable = (
                result.error is not None
                and result.error.code == ToolErrorCode.TIMEOUT
                and policy.can_retry
                and action.attempts < MAX_ATTEMPTS
            )
            if retryable:
                action.status = ActionStatus.RETRYABLE
            elif result.status == "SUCCEEDED":
                action.status = ActionStatus.SUCCEEDED
            else:
                action.status = ActionStatus.FAILED
            action.result_json = result.model_dump(mode="json")
        if retryable:
            raise ActionRetryableError("Tool timed out. Retry the same run step.")
        return result

    @staticmethod
    def _stop(
        action: ActionExecution, status: ActionStatus, code: ToolErrorCode, message: str
    ) -> ToolResult:
        now = datetime.now(UTC)
        result = ToolResult(
            execution_id=action.id,
            tool_name=action.tool_name,
            status="FAILED",
            error=ToolFailure(code=code, message=message),
            started_at=action.created_at,
            finished_at=now,
            duration_ms=0,
        )
        action.status = status
        action.result_json = result.model_dump(mode="json")
        return result
