import json

import httpx
from pydantic import BaseModel, Field, ValidationError

from ai_ops.agent.prompts import INSTRUCTIONS, prompt_data
from ai_ops.models.base import (
    ModelErrorCode,
    ModelFailure,
    ModelProviderError,
    ModelRequest,
    ModelResponse,
    TokenUsage,
)


class ChatMessage(BaseModel):
    content: str


class ChatResponse(BaseModel):
    model: str
    message: ChatMessage
    done: bool
    done_reason: str | None = None
    prompt_eval_count: int | None = Field(default=None, ge=0)
    eval_count: int | None = Field(default=None, ge=0)


class OllamaModelProvider:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.endpoint = f"{base_url.rstrip('/')}/api/chat"
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    async def generate_decision(self, request: ModelRequest) -> ModelResponse:
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                transport=self.transport,
                trust_env=False,
            ) as client:
                response = await client.post(
                    self.endpoint,
                    json={
                        "model": request.model_name,
                        "messages": [
                            {"role": "system", "content": INSTRUCTIONS},
                            {
                                "role": "user",
                                "content": json.dumps(prompt_data(request)),
                            },
                        ],
                        "format": request.output_schema,
                        "stream": False,
                        "think": False,
                        "options": {
                            "temperature": 0,
                            "num_predict": request.max_output_tokens,
                            "num_ctx": 8192,
                        },
                    },
                )
        except httpx.TimeoutException as error:
            raise ModelProviderError(
                ModelErrorCode.TIMEOUT, "Ollama request timed out"
            ) from error
        except httpx.RequestError as error:
            raise ModelProviderError(
                ModelErrorCode.CONNECTION_ERROR, "Ollama connection failed"
            ) from error
        if response.status_code >= 300:
            raise ModelProviderError(
                ModelErrorCode.PROVIDER_ERROR,
                f"Ollama returned HTTP {response.status_code}",
            )
        try:
            chat = ChatResponse.model_validate_json(response.content)
        except ValidationError as error:
            raise ModelProviderError(
                ModelErrorCode.INVALID_RESPONSE, "Ollama returned an invalid response"
            ) from error
        result = ModelResponse(
            actual_model=chat.model,
            usage=TokenUsage(
                input_tokens=chat.prompt_eval_count, output_tokens=chat.eval_count
            ),
        )
        if not chat.done or chat.done_reason == "length":
            result.error = ModelFailure(
                code=ModelErrorCode.INCOMPLETE,
                message="Ollama response did not complete",
            )
        elif not chat.message.content.strip():
            result.error = ModelFailure(
                code=ModelErrorCode.INVALID_RESPONSE,
                message="Ollama returned no decision text",
            )
        else:
            result.output_text = chat.message.content
        return result
