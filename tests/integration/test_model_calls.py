import json
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text

from ai_ops.api.app import create_app
from ai_ops.config import Settings
from ai_ops.models.base import ModelCallResult, ModelProvider
from ai_ops.models.openai import OpenAIModelProvider
from ai_ops.models.providers import ModelProviders
from ai_ops.persistence.database import Database
from ai_ops.persistence.repositories.model_calls import ModelCallRepository

pytestmark = pytest.mark.integration


class HTTPProviders(ModelProviders):
    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.calls = 0
        self.override_text: str | None = None
        self.http_status = 200

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        body = json.loads(request.content)
        assert body["model"] == "test-model"
        decisions = [
            {
                "decision_type": "CALL_TOOL",
                "reason": "Inspect health",
                "tool_name": "get_service_health",
                "tool_arguments": {"service_name": "checkout-api"},
            },
            {
                "decision_type": "CALL_TOOL",
                "reason": "Inspect deployments",
                "tool_name": "get_recent_deployments",
                "tool_arguments": {"service_name": "checkout-api", "limit": 5},
            },
            {
                "decision_type": "CALL_TOOL",
                "reason": "Inspect logs",
                "tool_name": "search_logs",
                "tool_arguments": {
                    "service_name": "checkout-api",
                    "query": "timeout",
                    "start_time": "2026-11-12T08:00:00Z",
                    "end_time": "2026-11-12T08:10:00Z",
                    "limit": 50,
                },
            },
            {
                "decision_type": "ESCALATE",
                "reason": "Review v42 with the operator",
                "tool_name": None,
                "tool_arguments": None,
            },
        ]
        return httpx.Response(
            self.http_status,
            json={
                "id": f"resp_{self.calls}",
                "model": "test-model",
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": self.override_text
                                if self.override_text is not None
                                else json.dumps(decisions[min(self.calls - 1, 3)]),
                            }
                        ],
                    }
                ],
                "usage": {"input_tokens": 100, "output_tokens": 40},
                "error": "private-fake-key",
            },
        )

    def get(self, name: str) -> ModelProvider:
        if name == "openai":
            return OpenAIModelProvider(
                SecretStr("private-fake-key"),
                transport=httpx.MockTransport(self.respond),
            )
        return super().get(name)


@pytest.fixture
async def cloud(database_url: str) -> AsyncIterator[tuple[AsyncClient, HTTPProviders]]:
    settings = Settings(
        model_provider="mock", model_name="test-model", openai_api_key=None
    )
    providers = HTTPProviders(settings)
    database = Database(database_url)
    app = create_app(settings=settings, database=database, model_providers=providers)
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client, providers


async def start(client: AsyncClient, provider: str = "openai") -> dict[str, object]:
    incident = (
        await client.post(
            "/incidents",
            json={
                "title": "Latency",
                "service": "checkout-api",
                "severity": "SEV2",
                "description": "Latency after release",
                "started_at": "2026-11-12T08:00:00Z",
            },
        )
    ).json()
    response = await client.post(
        f"/incidents/{incident['id']}/runs", json={"model_provider": provider}
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def tick(client: AsyncClient, run: dict[str, object]) -> dict[str, object]:
    response = await client.post(
        f"/runs/{run['id']}/step",
        json={"expected_sequence_number": run["sequence_number"]},
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def test_real_http_adapter_drives_complete_run_and_pins_model(
    cloud: tuple[AsyncClient, HTTPProviders], database_url: str
) -> None:
    client, providers = cloud
    run = await start(client)
    providers.settings.model_name = "changed-after-creation"
    for _ in range(30):
        if run["status"] != "ACTIVE":
            break
        run = await tick(client, run)
    assert run["status"] == "ESCALATED"
    assert run["model_provider"] == "openai"
    assert run["model_name"] == "test-model"
    assert providers.calls == 4
    calls = (await client.get(f"/runs/{run['id']}/model-calls")).json()
    assert len(calls) == 4
    assert all(call["status"] == "SUCCEEDED" for call in calls)
    assert sum(call["input_tokens"] for call in calls) == 400
    assert sum(call["output_tokens"] for call in calls) == 160
    assert "private-fake-key" not in json.dumps(calls)
    database = Database(database_url)
    try:
        async with database.engine.connect() as connection:
            assert (
                await connection.scalar(
                    text(
                        "SELECT count(*) FROM model_calls mc "
                        "JOIN run_steps rs ON mc.step_id=rs.id "
                        "WHERE mc.run_id=:run_id AND rs.run_id=mc.run_id"
                    ),
                    {"run_id": UUID(str(run["id"]))},
                )
                == 4
            )
    finally:
        await database.dispose()
    fresh_database = Database(database_url)
    fresh = create_app(settings=Settings(), database=fresh_database)
    async with fresh.router.lifespan_context(fresh):
        async with AsyncClient(
            transport=ASGITransport(app=fresh), base_url="http://new"
        ) as reopened:
            assert (
                await reopened.get(f"/runs/{run['id']}/model-calls")
            ).json() == calls


@pytest.mark.parametrize(
    ("output_text", "code"),
    [
        ("Plain prose", "INVALID_DECISION"),
        (
            json.dumps(
                {
                    "decision_type": "CALL_TOOL",
                    "reason": "Bad",
                    "tool_name": "shell",
                    "tool_arguments": {},
                }
            ),
            "UNKNOWN_TOOL",
        ),
    ],
)
async def test_invalid_model_output_is_recorded_without_executing_tools(
    cloud: tuple[AsyncClient, HTTPProviders],
    database_url: str,
    output_text: str,
    code: str,
) -> None:
    client, providers = cloud
    providers.override_text = output_text
    run = await start(client)
    for _ in range(4):
        run = await tick(client, run)
    assert run["status"] == "FAILED"
    calls = (await client.get(f"/runs/{run['id']}/model-calls")).json()
    assert len(calls) == 1 and calls[0]["status"] == "FAILED"
    assert calls[0]["error_json"]["code"] == code
    assert calls[0]["input_tokens"] == 100
    if code == "UNKNOWN_TOOL":
        steps = (await client.get(f"/runs/{run['id']}/steps")).json()
        policy_decision = steps[-1]["payload_json"]["policy_decision"]
        assert policy_decision["outcome"] == "DENY"
        assert policy_decision["rule"] == "UNKNOWN_TOOL"
    database = Database(database_url)
    try:
        async with database.engine.connect() as connection:
            assert (
                await connection.scalar(text("SELECT count(*) FROM tool_executions"))
                == 0
            )
    finally:
        await database.dispose()


async def test_http_rate_limit_is_persisted_safely(
    cloud: tuple[AsyncClient, HTTPProviders],
) -> None:
    client, providers = cloud
    providers.http_status = 429
    run = await start(client)
    for _ in range(4):
        run = await tick(client, run)
    assert run["status"] == "FAILED"
    calls = (await client.get(f"/runs/{run['id']}/model-calls")).json()
    assert calls[0]["error_json"]["code"] == "RATE_LIMITED"
    assert calls[0]["input_tokens"] is None
    assert "private-fake-key" not in json.dumps(calls)
    assert providers.calls == 1


async def test_rollback_proposal_pauses_with_policy_and_without_execution(
    cloud: tuple[AsyncClient, HTTPProviders], database_url: str
) -> None:
    client, providers = cloud
    proposal = {
        "decision_type": "CALL_TOOL",
        "reason": "Review the previous version",
        "tool_name": "rollback_deployment",
        "tool_arguments": {"service_name": "checkout-api", "target_version": "v41"},
    }
    providers.override_text = json.dumps(proposal)
    run = await start(client)
    for _ in range(4):
        run = await tick(client, run)

    assert run["current_state"] == "AWAITING_APPROVAL"
    assert run["pending_decision"] == proposal
    steps = (await client.get(f"/runs/{run['id']}/steps")).json()
    calls = (await client.get(f"/runs/{run['id']}/model-calls")).json()
    assert providers.calls == 1
    assert steps[-1]["step_type"] == "APPROVAL_REQUIRED"
    payload = steps[-1]["payload_json"]
    assert payload["policy_decision"]["outcome"] == "REQUIRE_APPROVAL"
    assert payload["decision"] == proposal
    assert payload["model_call_id"] == calls[0]["id"]
    assert calls[0]["step_id"] == steps[-1]["id"]
    assert (
        await client.post(
            f"/runs/{run['id']}/step",
            json={"expected_sequence_number": run["sequence_number"]},
        )
    ).status_code == 409

    database = Database(database_url)
    try:
        async with database.engine.connect() as connection:
            assert (
                await connection.scalar(text("SELECT count(*) FROM tool_executions"))
                == 0
            )
    finally:
        await database.dispose()


async def test_model_call_persistence_failure_rolls_back_decision(
    cloud: tuple[AsyncClient, HTTPProviders], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, providers = cloud
    run = await start(client)
    for _ in range(3):
        run = await tick(client, run)
    assert run["current_state"] == "PLAN"

    async def fail_record(
        self: ModelCallRepository, result: ModelCallResult, run_id: UUID, step_id: UUID
    ) -> None:
        raise RuntimeError("Injected record failure")

    monkeypatch.setattr(ModelCallRepository, "record", fail_record)
    with pytest.raises(RuntimeError, match="Injected record"):
        await tick(client, run)
    assert (await client.get(f"/runs/{run['id']}")).json() == run
    assert (await client.get(f"/runs/{run['id']}/model-calls")).json() == []
    assert providers.calls == 1


async def test_mock_calls_are_audited_without_fake_tokens(client: AsyncClient) -> None:
    run = await start(client, "mock")
    for _ in range(4):
        run = await tick(client, run)
    calls = (await client.get(f"/runs/{run['id']}/model-calls")).json()
    assert len(calls) == 1
    assert calls[0]["provider"] == "mock"
    assert calls[0]["input_tokens"] is None
    assert calls[0]["decision_json"]["tool_name"] == "get_service_health"
    assert (await client.get(f"/runs/{uuid4()}/model-calls")).status_code == 404


async def test_unconfigured_cloud_run_is_rejected_without_provider_call(
    client: AsyncClient,
) -> None:
    incident = (
        await client.post(
            "/incidents",
            json={
                "title": "Latency",
                "service": "checkout-api",
                "severity": "SEV2",
                "description": "Slow",
                "started_at": "2026-11-12T08:00:00Z",
            },
        )
    ).json()
    response = await client.post(
        f"/incidents/{incident['id']}/runs", json={"model_provider": "openai"}
    )
    assert response.status_code == 503
