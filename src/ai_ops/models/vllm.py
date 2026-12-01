import json
from time import perf_counter

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError

from ai_ops.agent.prompts import INSTRUCTIONS, prompt_data
from ai_ops.models.base import (
    ModelErrorCode,
    ModelFailure,
    ModelProviderError,
    ModelRequest,
    ModelResponse,
    TokenUsage,
)


class Usage(BaseModel):
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)


class Delta(BaseModel):
    content: str | None = None


class Choice(BaseModel):
    delta: Delta
    finish_reason: str | None = None


class Chunk(BaseModel):
    id: str
    model: str
    choices: list[Choice] = Field(max_length=1)
    usage: Usage | None = None


class VLLMProvider:
    def __init__(
        self,
        base_url: str,
        api_key: SecretStr | None,
        seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        origin = base_url.rstrip("/")
        prefix = origin if origin.endswith("/v1") else f"{origin}/v1"
        self.endpoint = f"{prefix}/chat/completions"
        self.api_key = api_key
        self.seconds = seconds
        self.transport = transport

    async def generate_decision(self, request: ModelRequest) -> ModelResponse:
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key.get_secret_value()}"
        body = {
            "model": request.model_name,
            "messages": [
                {"role": "system", "content": INSTRUCTIONS},
                {"role": "user", "content": json.dumps(prompt_data(request))},
            ],
            "temperature": 0,
            "max_tokens": request.max_output_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "agent_decision",
                    "strict": True,
                    "schema": request.output_schema,
                },
            },
        }
        started = perf_counter()
        try:
            async with (
                httpx.AsyncClient(
                    timeout=self.seconds, transport=self.transport, trust_env=False
                ) as client,
                client.stream(
                    "POST", self.endpoint, headers=headers, json=body
                ) as response,
            ):
                if response.status_code >= 300:
                    code = {
                        401: ModelErrorCode.AUTHENTICATION,
                        403: ModelErrorCode.AUTHENTICATION,
                        429: ModelErrorCode.RATE_LIMITED,
                    }.get(response.status_code, ModelErrorCode.PROVIDER_ERROR)
                    raise ModelProviderError(
                        code, f"vLLM returned HTTP {response.status_code}"
                    )
                return await read_completion(response, started)
        except httpx.TimeoutException as error:
            raise ModelProviderError(
                ModelErrorCode.TIMEOUT, "vLLM request timed out"
            ) from error
        except httpx.RequestError as error:
            raise ModelProviderError(
                ModelErrorCode.CONNECTION_ERROR, "vLLM connection failed"
            ) from error
        except ValidationError as error:
            raise ModelProviderError(
                ModelErrorCode.INVALID_RESPONSE, "vLLM returned an invalid stream"
            ) from error


async def read_completion(response: httpx.Response, started: float) -> ModelResponse:
    pieces: list[str] = []
    size = 0
    first = None
    last = None
    usage = TokenUsage()
    finish = None
    done = False
    result = ModelResponse()
    async for line in response.aiter_lines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            done = True
            break
        chunk = Chunk.model_validate_json(data)
        result.response_id = chunk.id
        result.actual_model = chunk.model
        if chunk.usage:
            usage = TokenUsage(
                input_tokens=chunk.usage.prompt_tokens,
                output_tokens=chunk.usage.completion_tokens,
            )
        if chunk.choices:
            choice = chunk.choices[0]
            finish = choice.finish_reason or finish
            content = choice.delta.content
            if content:
                last = perf_counter()
                if first is None:
                    first = last
                size += len(content)
                if size > 16000:
                    raise ModelProviderError(
                        ModelErrorCode.INVALID_DECISION,
                        "vLLM decision exceeded its size limit",
                    )
                pieces.append(content)
    result.usage = usage
    if first is not None and last is not None:
        result.first_token_latency_ms = (first - started) * 1000
        if last > first and usage.output_tokens and usage.output_tokens > 1:
            result.generation_tokens_per_second = (usage.output_tokens - 1) / (
                last - first
            )
    if not done or finish != "stop" or first is None:
        code = (
            ModelErrorCode.INCOMPLETE
            if finish == "length"
            else ModelErrorCode.INVALID_RESPONSE
        )
        result.error = ModelFailure(
            code=code, message="vLLM did not return a complete decision"
        )
    else:
        result.output_text = "".join(pieces)
    return result
