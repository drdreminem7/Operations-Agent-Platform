from abc import ABC, abstractmethod
from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.domain.policy import PolicyDecision


class PermissionLevel(StrEnum):
    READ = "READ"
    WRITE_LOW_RISK = "WRITE_LOW_RISK"
    WRITE_HIGH_RISK = "WRITE_HIGH_RISK"
    ADMIN = "ADMIN"


class ToolMetadata(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    description: str = Field(min_length=1)
    permission_level: PermissionLevel = PermissionLevel.READ
    side_effects: bool = False
    approval_required: bool = False
    timeout_seconds: float = Field(default=2, gt=0, le=30)
    retry_policy: Literal[
        "NO_RETRY", "READ_ONLY_IDEMPOTENT", "WRITE_IDEMPOTENT", "WRITE_NON_IDEMPOTENT"
    ] = "NO_RETRY"
    idempotency_policy: Literal["READ_ONLY", "DURABLE_ACTION", "UNSPECIFIED"] = (
        "READ_ONLY"
    )


class ToolErrorCode(StrEnum):
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    TIMEOUT = "TIMEOUT"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    SERVICE_NOT_FOUND = "SERVICE_NOT_FOUND"
    DEPLOYMENT_NOT_FOUND = "DEPLOYMENT_NOT_FOUND"
    APPROVAL_EXPIRED = "APPROVAL_EXPIRED"
    APPROVAL_MISMATCH = "APPROVAL_MISMATCH"
    APPROVAL_STALE = "APPROVAL_STALE"
    EXECUTION_IN_DOUBT = "EXECUTION_IN_DOUBT"
    RETRY_EXHAUSTED = "RETRY_EXHAUSTED"


class ToolFailure(BaseModel):
    code: ToolErrorCode
    message: str


class ToolResult(BaseModel):
    execution_id: UUID
    tool_name: str
    status: Literal["SUCCEEDED", "FAILED"]
    output: dict[str, object] | None = None
    error: ToolFailure | None = None
    policy_decision: PolicyDecision | None = None
    started_at: datetime
    finished_at: datetime
    duration_ms: float


class ToolExecutionError(Exception):
    def __init__(self, code: ToolErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class Tool(ABC):
    metadata: ToolMetadata
    input_model: type[BaseModel]
    output_model: type[BaseModel]

    def validate_input(self, arguments: dict[str, object]) -> BaseModel:
        return self.input_model.model_validate(arguments)

    async def approval_version(
        self, arguments: BaseModel, session: AsyncSession | None = None
    ) -> str | None:
        return None

    async def execute_in_transaction(
        self,
        arguments: BaseModel,
        session: AsyncSession,
        expected_version: str | None = None,
    ) -> object:
        return await self.execute(arguments)

    @abstractmethod
    async def execute(self, arguments: BaseModel) -> object:
        raise NotImplementedError
