import asyncio
from typing import Literal

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

from ai_ops.tools.base import (
    PermissionLevel,
    Tool,
    ToolErrorCode,
    ToolMetadata,
)
from ai_ops.tools.executor import ToolExecutor
from ai_ops.tools.registry import ToolRegistry


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    value: int


class Output(BaseModel):
    model_config = ConfigDict(strict=True)

    doubled: int


class ExampleTool(Tool):
    input_model = Input
    output_model = Output

    def __init__(
        self,
        behavior: Literal[
            "success", "timeout", "exception", "invalid_output"
        ] = "success",
        metadata: ToolMetadata | None = None,
    ) -> None:
        self.metadata = metadata or ToolMetadata(
            name="example", description="Test tool"
        )
        self.behavior = behavior
        self.calls = 0

    async def execute(self, arguments: BaseModel) -> object:
        self.calls += 1
        data = Input.model_validate(arguments)
        if self.behavior == "timeout":
            await asyncio.sleep(10)
        if self.behavior == "exception":
            raise RuntimeError("Internal details and secret credentials")
        if self.behavior == "invalid_output":
            return {"doubled": "invalid"}
        return Output(doubled=data.value * 2)


def executor_for(tool: Tool) -> ToolExecutor:
    registry = ToolRegistry()
    registry.register(tool)
    return ToolExecutor(registry)


async def test_success_validates_and_returns_timed_result() -> None:
    tool = ExampleTool()
    result = await executor_for(tool).execute("example", {"value": 5})
    assert result.status == "SUCCEEDED"
    assert result.output == {"doubled": 10}
    assert result.error is None
    assert result.finished_at >= result.started_at
    assert result.duration_ms >= 0
    assert tool.calls == 1


async def test_unknown_tool_returns_structured_failure() -> None:
    result = await ToolExecutor(ToolRegistry()).execute("missing", {})
    assert result.status == "FAILED"
    assert result.error is not None
    assert result.error.code == ToolErrorCode.UNKNOWN_TOOL


@pytest.mark.parametrize("arguments", [{}, {"value": "5"}, {"value": 5, "extra": True}])
async def test_invalid_arguments_never_execute(arguments: dict[str, object]) -> None:
    tool = ExampleTool()
    result = await executor_for(tool).execute("example", arguments)
    assert result.error is not None
    assert result.error.code == ToolErrorCode.INVALID_ARGUMENTS
    assert tool.calls == 0


async def test_timeout_is_cancelled_without_retry() -> None:
    tool = ExampleTool(
        "timeout",
        ToolMetadata(name="example", description="Slow tool", timeout_seconds=0.001),
    )
    result = await executor_for(tool).execute("example", {"value": 5})
    assert result.error is not None
    assert result.error.code == ToolErrorCode.TIMEOUT
    assert tool.calls == 1


async def test_exception_is_sanitized() -> None:
    result = await executor_for(ExampleTool("exception")).execute(
        "example", {"value": 5}
    )
    assert result.error is not None
    assert result.error.code == ToolErrorCode.INTERNAL_ERROR
    assert "secret" not in result.model_dump_json()
    assert result.output is None


async def test_output_schema_failure_discards_output() -> None:
    result = await executor_for(ExampleTool("invalid_output")).execute(
        "example", {"value": 5}
    )
    assert result.error is not None
    assert result.error.code == ToolErrorCode.INVALID_OUTPUT
    assert result.output is None


@pytest.mark.parametrize(
    "metadata",
    [
        ToolMetadata(
            name="example",
            description="Write",
            permission_level=PermissionLevel.WRITE_HIGH_RISK,
        ),
        ToolMetadata(
            name="example", description="Admin", permission_level=PermissionLevel.ADMIN
        ),
        ToolMetadata(name="example", description="Side effect", side_effects=True),
        ToolMetadata(name="example", description="Approval", approval_required=True),
    ],
)
async def test_read_guard_denies_risky_metadata(metadata: ToolMetadata) -> None:
    tool = ExampleTool(metadata=metadata)
    result = await executor_for(tool).execute("example", {"value": 5})
    assert result.error is not None
    assert result.error.code == ToolErrorCode.PERMISSION_DENIED
    assert tool.calls == 0


def test_registry_rejects_duplicate_names() -> None:
    registry = ToolRegistry()
    registry.register(ExampleTool())
    with pytest.raises(ValueError, match="already registered"):
        registry.register(ExampleTool())


def test_definitions_publish_schemas_and_immutable_permissions() -> None:
    tool = ExampleTool()
    definition = executor_for(tool).registry.definitions()[0]
    assert definition.input_schema["required"] == ["value"]
    assert definition.output_schema["required"] == ["doubled"]
    assert definition.metadata.permission_level == PermissionLevel.READ
    with pytest.raises(ValidationError):
        tool.metadata.timeout_seconds = 30


async def test_external_cancellation_propagates() -> None:
    task = asyncio.create_task(
        executor_for(ExampleTool("timeout")).execute("example", {"value": 5})
    )
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
