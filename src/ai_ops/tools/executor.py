import asyncio
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from pydantic import ValidationError

from ai_ops.tools.base import (
    PermissionLevel,
    ToolErrorCode,
    ToolExecutionError,
    ToolFailure,
    ToolResult,
)
from ai_ops.tools.registry import ToolRegistry


class ToolExecutor:
    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    async def execute(self, name: str, arguments: dict[str, object]) -> ToolResult:
        started_at = datetime.now(UTC)
        start = perf_counter()
        output: dict[str, object] | None = None
        failure: ToolFailure | None = None
        try:
            tool = self.registry.get(name)
            try:
                validated = tool.validate_input(arguments)
            except ValidationError as error:
                raise ToolExecutionError(
                    ToolErrorCode.INVALID_ARGUMENTS,
                    "Arguments do not match the tool input schema",
                ) from error
            metadata = tool.metadata
            if (
                metadata.permission_level != PermissionLevel.READ
                or metadata.side_effects
                or metadata.approval_required
            ):
                raise ToolExecutionError(
                    ToolErrorCode.PERMISSION_DENIED,
                    "Only read-only tools without approval requirements may execute",
                )
            async with asyncio.timeout(metadata.timeout_seconds):
                raw_output = await tool.execute(validated)
            try:
                output = tool.output_model.model_validate(raw_output).model_dump(
                    mode="json"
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
        except Exception:
            failure = ToolFailure(
                code=ToolErrorCode.INTERNAL_ERROR, message="Tool execution failed"
            )
        return ToolResult(
            execution_id=uuid4(),
            tool_name=name,
            status="FAILED" if failure else "SUCCEEDED",
            output=output,
            error=failure,
            started_at=started_at,
            finished_at=datetime.now(UTC),
            duration_ms=round((perf_counter() - start) * 1000, 3),
        )
