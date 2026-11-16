from typing import Literal

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError

from ai_ops.agent.prompts import response_payload
from ai_ops.models.base import (
    ModelErrorCode,
    ModelFailure,
    ModelProviderError,
    ModelRequest,
    ModelResponse,
    TokenUsage,
)


class ContentPart(BaseModel):
    type: str
    text: str | None = None


class OutputItem(BaseModel):
    type: str
    content: list[ContentPart] = Field(default_factory=list)


class InputDetails(BaseModel):
    cached_tokens: int | None = Field(default=None, ge=0)


class OutputDetails(BaseModel):
    reasoning_tokens: int | None = Field(default=None, ge=0)


class ResponseUsage(BaseModel):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    input_tokens_details: InputDetails | None = None
    output_tokens_details: OutputDetails | None = None


class ResponseEnvelope(BaseModel):
    id: str
    model: str
    status: Literal[
        "completed", "incomplete", "failed", "cancelled", "in_progress", "queued"
    ]
    output: list[OutputItem]
    usage: ResponseUsage | None = None


class OpenAIModelProvider:
    def __init__(
        self,
        api_key: SecretStr,
        timeout_seconds: float = 30,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    async def generate_decision(self, request: ModelRequest) -> ModelResponse:
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                transport=self.transport,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    "https://api.openai.com/v1/responses",
                    headers={
                        "Authorization": f"Bearer {self.api_key.get_secret_value()}"
                    },
                    json=response_payload(request),
                )
        except httpx.TimeoutException as error:
            raise ModelProviderError(
                ModelErrorCode.TIMEOUT, "Model request timed out"
            ) from error
        except httpx.RequestError as error:
            raise ModelProviderError(
                ModelErrorCode.CONNECTION_ERROR, "Model provider connection failed"
            ) from error
        if response.status_code >= 300:
            code = (
                ModelErrorCode.RATE_LIMITED
                if response.status_code == 429
                else ModelErrorCode.AUTHENTICATION
                if response.status_code in (401, 403)
                else ModelErrorCode.PROVIDER_ERROR
            )
            raise ModelProviderError(
                code, f"Model provider returned HTTP {response.status_code}"
            )
        try:
            envelope = ResponseEnvelope.model_validate_json(response.content)
        except ValidationError as error:
            raise ModelProviderError(
                ModelErrorCode.INVALID_RESPONSE,
                "Model provider returned an invalid response envelope",
            ) from error
        usage = TokenUsage()
        if envelope.usage is not None:
            source = envelope.usage
            usage = TokenUsage(
                input_tokens=source.input_tokens,
                output_tokens=source.output_tokens,
                cached_input_tokens=source.input_tokens_details.cached_tokens
                if source.input_tokens_details
                else None,
                reasoning_tokens=source.output_tokens_details.reasoning_tokens
                if source.output_tokens_details
                else None,
            )
        result = ModelResponse(
            usage=usage, response_id=envelope.id, actual_model=envelope.model
        )
        if envelope.status != "completed":
            result.error = ModelFailure(
                code=ModelErrorCode.INCOMPLETE,
                message="Model response did not complete",
            )
            return result
        parts = [
            part
            for item in envelope.output
            if item.type == "message"
            for part in item.content
        ]
        if any(part.type == "refusal" for part in parts):
            result.error = ModelFailure(
                code=ModelErrorCode.REFUSAL,
                message="Model refused the decision request",
            )
            return result
        texts = [
            part.text for part in parts if part.type == "output_text" and part.text
        ]
        if len(texts) != 1:
            result.error = ModelFailure(
                code=ModelErrorCode.INVALID_RESPONSE,
                message="Model response must contain one decision text",
            )
        else:
            result.output_text = texts[0]
        return result
