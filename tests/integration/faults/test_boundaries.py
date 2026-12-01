import asyncio
from collections.abc import AsyncIterator

import httpx
import pytest
from pydantic import BaseModel, HttpUrl, SecretStr
from sqlalchemy import text
from sqlalchemy.engine import make_url

from ai_ops.api.app import create_app
from ai_ops.config import Settings
from ai_ops.models.base import ModelProvider
from ai_ops.models.openai import OpenAIModelProvider
from ai_ops.persistence.database import Database
from ai_ops.tools.implementations.operations import GetServiceHealth
from tests.integration.test_model_calls import HTTPProviders, start, tick
from tests.integration.test_runs import advance, create_run

pytestmark = pytest.mark.integration


class FaultingProvider(HTTPProviders):
    def __init__(self, settings: Settings, fault: str) -> None:
        super().__init__(settings)
        self.fault = fault

    async def injected(self, request: httpx.Request) -> httpx.Response:
        if self.fault == "timeout":
            raise httpx.ReadTimeout("private transport details")
        if self.fault == "slow":
            await asyncio.sleep(0.2)
        if self.fault == "empty":
            return httpx.Response(
                200,
                json={
                    "id": "test",
                    "model": "test-model",
                    "status": "completed",
                    "output": [],
                },
            )
        return self.respond(request)

    def get(self, name: str) -> ModelProvider:
        assert name == "openai"
        return OpenAIModelProvider(
            SecretStr("fake-fault-suite-key"),
            transport=httpx.MockTransport(self.injected),
        )


@pytest.mark.parametrize(
    ("fault", "expected"),
    [
        ("timeout", "TIMEOUT"),
        ("429", "RATE_LIMITED"),
        ("500", "PROVIDER_ERROR"),
        ("malformed", "INVALID_DECISION"),
        ("empty", "INVALID_RESPONSE"),
        ("slow", "TIMEOUT"),
    ],
)
async def test_model_fault_persists_without_dispatch(
    database_url: str, fault: str, expected: str
) -> None:
    settings = Settings(
        environment="test",
        model_provider="mock",
        model_name="test-model",
        model_timeout_seconds=0.08 if fault == "slow" else 10,
        operator_token=None,
        approver_token=None,
    )
    providers = FaultingProvider(settings, fault)
    if fault.isdecimal():
        providers.http_status = int(fault)
    if fault == "malformed":
        providers.override_text = "{broken"
    database = Database(database_url)
    app = create_app(settings, database, providers)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        run = await start(client)
        for _ in range(4):
            run = await tick(client, run)
        assert run["current_state"] == "FAILED"
        calls = (
            (await client.get(f"/runs/{run['id']}/model-calls"))
            .raise_for_status()
            .json()
        )
        assert len(calls) == 1
        assert calls[0]["error_json"]["code"] == expected
        actions = await client.get(f"/runs/{run['id']}/action-executions")
        assert actions.raise_for_status().json() == []
        assert "private transport details" not in str(calls)
        assert "fake-fault-suite-key" not in str(calls)


@pytest.mark.parametrize(
    ("fault", "status", "code", "attempts"),
    [
        ("timeout", 503, "TIMEOUT", 2),
        ("network", 200, "INTERNAL_ERROR", 1),
        ("malformed", 200, "INVALID_OUTPUT", 1),
        ("partial", 200, "INVALID_OUTPUT", 1),
    ],
)
async def test_tool_fault_retains_expected_journal(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
    status: int,
    code: str,
    attempts: int,
) -> None:
    async def fail(
        tool: GetServiceHealth, arguments: BaseModel, **options: object
    ) -> object:
        if fault == "timeout":
            raise TimeoutError
        if fault == "network":
            raise ConnectionError("private simulated network details")
        if fault == "partial":
            return {"service_name": "checkout-api", "status": "degraded"}
        return ["invalid health payload"]

    monkeypatch.setattr(GetServiceHealth, "execute", fail)
    run = await create_run(client)
    for _ in range(5):
        run = await advance(client, run)
    for attempt in range(1, attempts + 1):
        response = await client.post(
            f"/runs/{run['id']}/step",
            json={"expected_sequence_number": run["sequence_number"]},
        )
        assert response.status_code == status
        actions = (
            (await client.get(f"/runs/{run['id']}/action-executions"))
            .raise_for_status()
            .json()
        )
        assert len(actions) == 1
        assert actions[0]["attempts"] == attempt
        assert actions[0]["result_json"]["error"]["code"] == code
        assert "private simulated network details" not in str(actions)
    if fault == "timeout":
        run = await advance(client, run)
    else:
        run = response.json()
    assert (await advance(client, run))["current_state"] == "FAILED"


@pytest.fixture
async def dropping_socket() -> AsyncIterator[int]:
    async def disconnect(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            async with asyncio.timeout(1):
                await reader.read(1024)
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_server(disconnect, "127.0.0.1", 0) as server:
        yield int(server.sockets[0].getsockname()[1])


async def test_actual_loopback_model_disconnect_is_audited(
    database_url: str, dropping_socket: int
) -> None:
    settings = Settings(
        environment="test",
        operator_token=None,
        approver_token=None,
        ollama_base_url=HttpUrl(f"http://127.0.0.1:{dropping_socket}"),
    )
    app = create_app(settings, Database(database_url))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        run = await start(client, "ollama")
        for _ in range(4):
            run = await tick(client, run)
        assert run["current_state"] == "FAILED"
        calls = (
            (await client.get(f"/runs/{run['id']}/model-calls"))
            .raise_for_status()
            .json()
        )
        assert calls[0]["error_json"]["code"] == "CONNECTION_ERROR"


async def test_unavailable_database_changes_readiness_only(
    database_url: str, dropping_socket: int
) -> None:
    unreachable = make_url(database_url).set(host="127.0.0.1", port=dropping_socket)
    app = create_app(
        Settings(environment="test", operator_token=None, approver_token=None),
        Database(unreachable.render_as_string(hide_password=False)),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
        asyncio.timeout(8),
    ):
        assert (await client.get("/health")).status_code == 200
        assert (await client.get("/ready")).status_code == 503


async def test_pool_reconnects_after_postgres_ends_its_idle_connection(
    database_url: str,
) -> None:
    pooled = Database(database_url)
    controller = Database(database_url)
    try:
        async with pooled.engine.connect() as connection:
            owned_pid = await connection.scalar(text("SELECT pg_backend_pid()"))
        async with controller.engine.begin() as connection:
            terminated = await connection.scalar(
                text("SELECT pg_terminate_backend(:pid, 5000)"), {"pid": owned_pid}
            )
            assert terminated is True
        async with pooled.engine.connect() as connection:
            assert await connection.scalar(text("SELECT pg_backend_pid()")) != owned_pid
    finally:
        await pooled.dispose()
        await controller.dispose()
