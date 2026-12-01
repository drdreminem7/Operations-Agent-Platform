import json
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import SecretStr

from ai_ops.domain.runs import AgentContext, IncidentSnapshot
from ai_ops.models.base import ModelErrorCode
from ai_ops.models.service import build_request, generate_decision
from ai_ops.models.vllm import VLLMProvider
from ai_ops.tools.bootstrap import build_tool_executor


@pytest.mark.parametrize(
    ("response_kind", "expected"),
    [
        ("ok", None),
        ("429", ModelErrorCode.RATE_LIMITED),
        ("truncated", ModelErrorCode.INVALID_RESPONSE),
        ("length", ModelErrorCode.INCOMPLETE),
        ("malformed", ModelErrorCode.INVALID_RESPONSE),
    ],
)
async def test_vllm_stream_uses_schema_accounts_usage_and_rejects_bad_responses(
    response_kind: str, expected: ModelErrorCode | None
) -> None:
    token = "local-vllm-fixture-key"

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == f"Bearer {token}"
        body = json.loads(request.content)
        assert body["response_format"]["type"] == "json_schema"
        assert body["stream_options"] == {"include_usage": True}
        if response_kind == "429":
            return httpx.Response(429)
        if response_kind == "malformed":
            return httpx.Response(200, text="data: {}\n\n")
        statement = json.dumps(
            {
                "decision_type": "CALL_TOOL",
                "root_cause": None,
                "reason": "Check health",
                "tool_name": "get_service_health",
                "tool_arguments": {"service_name": "checkout-api"},
            }
        )
        outputs: list[dict[str, object]] = [
            {"choices": [{"delta": {"content": statement[:50]}}]},
            {"choices": [{"delta": {"content": statement[50:]}}]},
            {
                "choices": [
                    {
                        "delta": {},
                        "finish_reason": "length"
                        if response_kind == "length"
                        else "stop",
                    }
                ]
            },
            {"choices": [], "usage": {"prompt_tokens": 70, "completion_tokens": 42}},
        ]
        lines = [
            "data: " + json.dumps({"id": "unit", "model": "fixture", **event})
            for event in outputs
        ]
        if response_kind != "truncated":
            lines.append("data: [DONE]")
        return httpx.Response(200, text="\n\n".join(lines) + "\n\n")

    executor = build_tool_executor()
    context = AgentContext(
        incident=IncidentSnapshot(
            title="Latency",
            service="checkout-api",
            severity="SEV2",
            description="Check evidence",
            started_at=datetime.now(UTC),
        ),
        evidence=[],
    )
    request = build_request(context, executor.registry, "fixture", "none", 10, 1024)
    provider = VLLMProvider(
        "http://inference.test/v1/", SecretStr(token), 3, httpx.MockTransport(respond)
    )
    call = await generate_decision(provider, "vllm", request, executor.registry, 3)
    if expected is not None:
        assert call.error is not None and call.error.code == expected
        assert call.decision is None
    else:
        assert call.error is None
        assert (
            call.decision is not None
            and call.decision.tool_name == "get_service_health"
        )
        assert call.usage.input_tokens == 70 and call.usage.output_tokens == 42
        assert isinstance(call.response_json["first_token_latency_ms"], float)
        assert isinstance(call.response_json["generation_tokens_per_second"], float)
    assert token not in str(call)
