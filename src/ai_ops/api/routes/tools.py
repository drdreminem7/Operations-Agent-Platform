from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.api.dependencies import get_session
from ai_ops.persistence.repositories.tool_executions import ToolExecutionRepository
from ai_ops.tools.base import ToolErrorCode, ToolResult
from ai_ops.tools.executor import ToolExecutor
from ai_ops.tools.registry import ToolDefinition

router = APIRouter(tags=["tools"])
Session = Annotated[AsyncSession, Depends(get_session)]


class ToolInvocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    arguments: dict[str, object] = Field(default_factory=dict, max_length=20)


class RequestValidationFailure(BaseModel):
    detail: list[dict[str, object]]


def get_tool_executor(request: Request) -> ToolExecutor:
    return cast(ToolExecutor, request.app.state.tool_executor)


Executor = Annotated[ToolExecutor, Depends(get_tool_executor)]


@router.get("/tools", response_model=list[ToolDefinition])
async def list_tools(executor: Executor) -> list[ToolDefinition]:
    return executor.registry.definitions()


@router.post(
    "/tools/{tool_name}/execute",
    response_model=ToolResult,
    responses={
        403: {"model": ToolResult},
        404: {"model": ToolResult},
        422: {"model": ToolResult | RequestValidationFailure},
        502: {"model": ToolResult},
        504: {"model": ToolResult},
    },
)
async def execute_tool(
    tool_name: Annotated[str, Path(min_length=1, max_length=64)],
    invocation: ToolInvocation,
    executor: Executor,
    session: Session,
    response: Response,
) -> ToolResult:
    async with session.begin():
        result = await executor.execute(
            tool_name, invocation.arguments, session=session
        )
        await ToolExecutionRepository(session).record(invocation.arguments, result)
    response.headers["Location"] = f"/tool-executions/{result.execution_id}"
    if result.error is not None:
        response.status_code = {
            ToolErrorCode.UNKNOWN_TOOL: 404,
            ToolErrorCode.INVALID_ARGUMENTS: 422,
            ToolErrorCode.PERMISSION_DENIED: 403,
            ToolErrorCode.TIMEOUT: 504,
            ToolErrorCode.INVALID_OUTPUT: 502,
            ToolErrorCode.INTERNAL_ERROR: 502,
            ToolErrorCode.SERVICE_NOT_FOUND: 404,
            ToolErrorCode.DEPLOYMENT_NOT_FOUND: 404,
            ToolErrorCode.APPROVAL_EXPIRED: 409,
            ToolErrorCode.APPROVAL_MISMATCH: 409,
            ToolErrorCode.APPROVAL_STALE: 409,
            ToolErrorCode.EXECUTION_IN_DOUBT: 409,
            ToolErrorCode.RETRY_EXHAUSTED: 503,
        }[result.error.code]
    return result


@router.get("/tool-executions/{execution_id}", response_model=ToolResult)
async def get_tool_execution(execution_id: UUID, session: Session) -> ToolResult:
    result = await ToolExecutionRepository(session).get(execution_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Tool execution not found")
    return result
