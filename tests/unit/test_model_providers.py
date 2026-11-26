import asyncio
import json
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import BaseModel, SecretStr, ValidationError

from ai_ops.agent.prompts import response_payload
from ai_ops.config import Settings
from ai_ops.domain.runs import AgentContext, IncidentSnapshot
from ai_ops.models.base import (
    ModelErrorCode,
    ModelProviderError,
    ModelRequest,
    ModelResponse,
)
from ai_ops.models.ollama import OllamaModelProvider
from ai_ops.models.openai import OpenAIModelProvider
from ai_ops.models.service import build_request, generate_decision
from ai_ops.tools.base import PermissionLevel, Tool, ToolMetadata
from ai_ops.tools.bootstrap import build_tool_executor
from ai_ops.tools.implementations.operations import ServiceInput


def model_request() -> ModelRequest:
    return build_request(
        AgentContext(
            incident=IncidentSnapshot(
                title="Latency",
                service="checkout-api",
                severity="SEV2",
                description="Checkout is slow",
                started_at=datetime(2026, 11, 12, 8, tzinfo=UTC),
            ),
            evidence=[],
        ),
        build_tool_executor().registry,
        "gpt-6-luna",
        "low",
        27,
        2048,
    )


def valid_decision() -> dict[str, object]:
    return {
        "decision_type": "CALL_TOOL",
        "reason": "Inspect service health",
        "tool_name": "get_service_health",
        "tool_arguments": {"service_name": "checkout-api"},
    }


def envelope(text: str | None = None) -> dict[str, object]:
    return {
        "id": "resp_test",
        "model": "gpt-6-luna",
        "status": "completed",
        "output": [
            {
                "type": "message",
                "content": [
                    {
                        "type": "output_text",
                        "text": text or json.dumps(valid_decision()),
                    }
                ],
            }
        ],
        "usage": {
            "input_tokens": 100,
            "output_tokens": 40,
            "input_tokens_details": {"cached_tokens": 20},
            "output_tokens_details": {"reasoning_tokens": 10},
        },
    }


class FixedProvider:
    def __init__(self, text: str) -> None:
        self.text = text

    async def generate_decision(self, request: ModelRequest) -> ModelResponse:
        return ModelResponse(output_text=self.text)


async def test_openai_request_and_token_usage_are_normalized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://api.openai.com/v1/responses"
        assert request.headers["authorization"] == "Bearer test-secret"
        payload = json.loads(request.content)
        assert "test-secret" not in request.content.decode()
        assert payload["store"] is False
        assert payload["text"]["format"]["strict"] is True
        assert payload["reasoning"] == {"effort": "low"}
        data = json.loads(payload["input"])
        assert data["incident"]["service"] == "checkout-api"
        assert data["current_state"] == "PLAN"
        assert set(
            schema["metadata"]["name"] for schema in data["available_tools"]
        ) == {
            "get_service_health",
            "get_recent_deployments",
            "search_logs",
            "rollback_deployment",
        }
        return httpx.Response(200, json=envelope())

    provider = OpenAIModelProvider(
        SecretStr("test-secret"), transport=httpx.MockTransport(handler)
    )
    result = await generate_decision(
        provider, "openai", model_request(), build_tool_executor().registry, 1
    )
    assert result.error is None
    assert result.decision is not None
    assert result.decision.tool_name == "get_service_health"
    assert result.usage.input_tokens == 100
    assert result.usage.output_tokens == 40
    assert result.usage.cached_input_tokens == 20
    assert result.usage.reasoning_tokens == 10
    assert result.latency_ms >= 0
    assert "test-secret" not in result.model_dump_json()


@pytest.mark.parametrize(
    ("done_reason", "expected"), [("stop", None), ("length", "INCOMPLETE")]
)
async def test_ollama_structured_chat_uses_same_decision_boundary(
    done_reason: str, expected: str | None
) -> None:
    model_input = model_request().model_copy(update={"model_name": "qwen3:4b"})

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://localhost:11434/api/chat"
        assert "authorization" not in request.headers
        payload = json.loads(request.content)
        assert payload["model"] == "qwen3:4b"
        assert payload["format"] == model_input.output_schema
        assert payload["stream"] is False
        assert payload["think"] is False
        return httpx.Response(
            200,
            json={
                "model": "qwen3:4b",
                "message": {"content": json.dumps(valid_decision())},
                "done": True,
                "done_reason": done_reason,
                "prompt_eval_count": 100,
                "eval_count": 40,
            },
        )

    provider = OllamaModelProvider(
        "http://localhost:11434", 1, transport=httpx.MockTransport(handler)
    )
    result = await generate_decision(
        provider, "ollama", model_input, build_tool_executor().registry, 1
    )
    assert result.usage.input_tokens == 100
    assert result.usage.output_tokens == 40
    if expected is None:
        assert result.error is None
        assert result.policy_decision is not None
        assert result.policy_decision.outcome == "ALLOW"
        assert result.decision is not None
        assert result.decision.tool_name == "get_service_health"
    else:
        assert result.error is not None and result.error.code == expected
        assert result.decision is None


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "PROVIDER_ERROR"),
        (401, "AUTHENTICATION"),
        (403, "AUTHENTICATION"),
        (429, "RATE_LIMITED"),
        (500, "PROVIDER_ERROR"),
    ],
)
async def test_http_errors_are_translated_without_response_body(
    status: int, code: str
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status, json={"error": "test-secret diagnostic"})

    provider = OpenAIModelProvider(
        SecretStr("test-secret"), transport=httpx.MockTransport(handler)
    )
    result = await generate_decision(
        provider, "openai", model_request(), build_tool_executor().registry, 1
    )
    assert result.error is not None and result.error.code == code
    assert "test-secret" not in result.model_dump_json()
    assert calls == 1
    assert result.usage.input_tokens is None


@pytest.mark.parametrize(
    ("status", "content", "code"),
    [
        ("incomplete", [], "INCOMPLETE"),
        ("completed", [{"type": "refusal", "refusal": "No"}], "REFUSAL"),
        ("completed", [], "INVALID_RESPONSE"),
    ],
)
async def test_incomplete_refusal_and_empty_output_keep_usage(
    status: str, content: list[dict[str, str]], code: str
) -> None:
    data = {
        **envelope(),
        "status": status,
        "output": [{"type": "message", "content": content}],
    }
    provider = OpenAIModelProvider(
        SecretStr("fake"),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=data)),
    )
    result = await generate_decision(
        provider, "openai", model_request(), build_tool_executor().registry, 1
    )
    assert result.error is not None and result.error.code == code
    assert result.usage.output_tokens == 40


@pytest.mark.parametrize("body", [b"not JSON", b"{}"])
async def test_invalid_provider_envelope_is_rejected(body: bytes) -> None:
    provider = OpenAIModelProvider(
        SecretStr("fake"),
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=body)
        ),
    )
    result = await generate_decision(
        provider, "openai", model_request(), build_tool_executor().registry, 1
    )
    assert (
        result.error is not None
        and result.error.code == ModelErrorCode.INVALID_RESPONSE
    )


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("{invalid", "INVALID_DECISION"),
        ("I would inspect service health", "INVALID_DECISION"),
        (json.dumps({"reason": "Missing required field"}), "INVALID_DECISION"),
        (
            json.dumps({**valid_decision(), "decision_type": "INVENT_STATE"}),
            "INVALID_DECISION",
        ),
        (json.dumps({**valid_decision(), "reason": "x" * 2001}), "INVALID_DECISION"),
        (json.dumps({**valid_decision(), "tool_name": "missing"}), "UNKNOWN_TOOL"),
        (
            json.dumps(
                {
                    **valid_decision(),
                    "tool_arguments": {"service_name": "payment-service"},
                }
            ),
            "INVALID_ARGUMENTS",
        ),
        (
            json.dumps(
                {
                    **valid_decision(),
                    "tool_arguments": {"service_name": "checkout-api", "extra": True},
                }
            ),
            "INVALID_ARGUMENTS",
        ),
        (
            json.dumps(
                {
                    **valid_decision(),
                    "tool_name": "search_logs",
                    "tool_arguments": {
                        "service_name": "checkout-api",
                        "start_time": "2026-11-12T09:00:00Z",
                        "end_time": "2026-11-12T08:00:00Z",
                        "limit": 500,
                    },
                }
            ),
            "INVALID_ARGUMENTS",
        ),
    ],
)
async def test_structured_decision_failure_cases(text: str, code: str) -> None:
    result = await generate_decision(
        FixedProvider(text), "mock", model_request(), build_tool_executor().registry, 1
    )
    assert result.decision is None
    assert result.error is not None and result.error.code == code


class UnsafeTool(Tool):
    metadata = ToolMetadata(
        name="restart",
        description="Unsafe",
        permission_level=PermissionLevel.WRITE_HIGH_RISK,
    )
    input_model = ServiceInput
    output_model = ServiceInput

    async def execute(self, arguments: BaseModel) -> object:
        raise AssertionError("Unsafe tool must not execute")


async def test_prohibited_tool_is_hidden_and_rejected() -> None:
    registry = build_tool_executor().registry
    registry.register(UnsafeTool())
    template = model_request()
    request = build_request(
        template.context,
        registry,
        template.model_name,
        template.reasoning_effort,
        template.remaining_steps,
        template.max_output_tokens,
    )
    assert "restart" not in json.dumps(request.output_schema)
    result = await generate_decision(
        FixedProvider(json.dumps({**valid_decision(), "tool_name": "restart"})),
        "mock",
        request,
        registry,
        1,
    )
    assert (
        result.error is not None and result.error.code == ModelErrorCode.PROHIBITED_TOOL
    )


async def test_application_timeout_cancels_slow_provider() -> None:
    class SlowProvider:
        async def generate_decision(self, request: ModelRequest) -> ModelResponse:
            await asyncio.sleep(10)
            return ModelResponse()

    result = await generate_decision(
        SlowProvider(), "mock", model_request(), build_tool_executor().registry, 0.001
    )
    assert result.error is not None and result.error.code == ModelErrorCode.TIMEOUT


@pytest.mark.parametrize(
    "error", [httpx.ReadTimeout("private"), httpx.ConnectError("private")]
)
async def test_transport_failures_are_translated(error: httpx.RequestError) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    provider = OpenAIModelProvider(
        SecretStr("fake"), transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ModelProviderError) as caught:
        await provider.generate_decision(model_request())
    assert caught.value.code in (
        ModelErrorCode.TIMEOUT,
        ModelErrorCode.CONNECTION_ERROR,
    )
    assert "private" not in str(caught.value)


def test_strict_schema_requires_every_property_and_has_no_credentials() -> None:
    payload = response_payload(model_request())
    wire = json.loads(json.dumps(payload))
    schema = wire["text"]["format"]["schema"]
    assert set(schema["required"]) == set(schema["properties"])
    assert schema["additionalProperties"] is False
    for arguments in schema["properties"]["tool_arguments"]["anyOf"][:-1]:
        assert set(arguments["required"]) == set(arguments["properties"])
        assert arguments["additionalProperties"] is False


def test_openai_default_requires_key_and_secrets_are_hidden() -> None:
    with pytest.raises(ValidationError):
        Settings(model_provider="openai", openai_api_key=None)
    settings = Settings(
        model_provider="openai", openai_api_key=SecretStr("private-key")
    )
    assert "private-key" not in repr(settings)
