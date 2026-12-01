import asyncio
from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID, uuid4

from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.domain.approvals import ApprovalGrant
from ai_ops.domain.policy import PolicyDecision, PolicyOutcome
from ai_ops.telemetry import event, span
from ai_ops.tools.base import (
    ToolErrorCode,
    ToolExecutionError,
    ToolFailure,
    ToolResult,
)
from ai_ops.tools.policy import PolicyEngine
from ai_ops.tools.registry import ToolRegistry


class ToolExecutor:
    def __init__(
        self, registry: ToolRegistry, policy: PolicyEngine | None = None
    ) -> None:
        self.registry = registry
        self.policy = policy or PolicyEngine()

    async def approval_version(
        self,
        name: str,
        arguments: dict[str, object],
        session: AsyncSession | None = None,
    ) -> str | None:
        tool = self.registry.get(name)
        return await tool.approval_version(tool.validate_input(arguments), session)

    async def execute(
        self,
        name: str,
        arguments: dict[str, object],
        *,
        incident_service: str | None = None,
        run_id: UUID | None = None,
        approval: ApprovalGrant | None = None,
        session: AsyncSession | None = None,
    ) -> ToolResult:
        tool = self.registry.find(name)
        tool_name = tool.metadata.name if tool else None
        with span("tool.execute") as operation:
            if tool_name:
                operation.set_attribute("tool.name", tool_name)
            result = await self._execute(
                name, arguments, incident_service, run_id, approval, session
            )
            operation.set_attribute("tool.status", result.status)
            if result.error:
                operation.set_attribute("error.code", result.error.code)
            event(
                "tool.completed",
                run_id=str(run_id) if run_id else None,
                tool_name=tool_name,
                status=result.status,
                error_code=result.error.code if result.error else None,
            )
            return result

    async def _execute(
        self,
        name: str,
        arguments: dict[str, object],
        incident_service: str | None,
        run_id: UUID | None,
        approval: ApprovalGrant | None,
        session: AsyncSession | None,
    ) -> ToolResult:
        started_at = datetime.now(UTC)
        start = perf_counter()
        output: dict[str, object] | None = None
        failure: ToolFailure | None = None
        decision: PolicyDecision | None = None
        savepoint = await session.begin_nested() if session is not None else None
        try:
            tool = self.registry.find(name)
            if tool is None:
                decision = self.policy.evaluate(None)
                raise ToolExecutionError(ToolErrorCode.UNKNOWN_TOOL, decision.reason)
            try:
                validated = tool.validate_input(arguments)
            except ValidationError as error:
                raise ToolExecutionError(
                    ToolErrorCode.INVALID_ARGUMENTS,
                    "Arguments do not match the tool input schema",
                ) from error
            metadata = tool.metadata
            decision = self.policy.evaluate(
                metadata, service=incident_service, arguments=arguments
            )
            if decision.outcome == PolicyOutcome.DENY or (
                decision.outcome == PolicyOutcome.REQUIRE_APPROVAL and approval is None
            ):
                raise ToolExecutionError(
                    ToolErrorCode.PERMISSION_DENIED, decision.reason
                )
            if approval is not None:
                if datetime.now(UTC) >= approval.expires_at:
                    raise ToolExecutionError(
                        ToolErrorCode.APPROVAL_EXPIRED, "Approval has expired"
                    )
                if run_id is None or not approval.matches(run_id, name, arguments):
                    raise ToolExecutionError(
                        ToolErrorCode.APPROVAL_MISMATCH,
                        "Approved action does not match the current request",
                    )
                try:
                    current_version = await tool.approval_version(validated, session)
                except ToolExecutionError as error:
                    raise ToolExecutionError(
                        ToolErrorCode.APPROVAL_STALE,
                        "Approved action is no longer available in the simulator",
                    ) from error
                if current_version != approval.environment_version:
                    raise ToolExecutionError(
                        ToolErrorCode.APPROVAL_STALE,
                        "Simulator changed since approval was requested",
                    )
            async with asyncio.timeout(metadata.timeout_seconds):
                if session is None:
                    raw_output = await tool.execute(validated)
                else:
                    raw_output = await tool.execute_in_transaction(
                        validated,
                        session,
                        approval.environment_version if approval else None,
                    )
            try:
                values = (
                    raw_output.model_dump()
                    if isinstance(raw_output, BaseModel)
                    else raw_output
                )
                output = tool.output_model.model_validate(values).model_dump(
                    mode="json"
                )
                service = validated.model_dump().get("service_name")
                if (
                    service is not None
                    and output.get("service_name", service) != service
                ):
                    raise ToolExecutionError(
                        ToolErrorCode.INVALID_OUTPUT,
                        "Tool result identifies a different service",
                    )
            except ValidationError as error:
                raise ToolExecutionError(
                    ToolErrorCode.INVALID_OUTPUT,
                    "Tool output does not match its declared schema",
                ) from error
        except ToolExecutionError as error:
            failure = ToolFailure(code=error.code, message=error.message)
        except TimeoutError:
            failure = ToolFailure(
                code=ToolErrorCode.TIMEOUT,
                message="Tool execution exceeded its timeout",
            )
        except SQLAlchemyError:
            raise
        except Exception:
            failure = ToolFailure(
                code=ToolErrorCode.INTERNAL_ERROR, message="Tool execution failed"
            )
        if savepoint is not None:
            if failure is None:
                await savepoint.commit()
            else:
                await savepoint.rollback()
        return ToolResult(
            execution_id=uuid4(),
            tool_name=name,
            status="FAILED" if failure else "SUCCEEDED",
            output=output,
            error=failure,
            policy_decision=decision,
            started_at=started_at,
            finished_at=datetime.now(UTC),
            duration_ms=round((perf_counter() - start) * 1000, 3),
        )
