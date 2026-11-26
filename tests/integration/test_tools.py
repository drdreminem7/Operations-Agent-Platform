import asyncio
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from sqlalchemy import text

from ai_ops.api.app import create_app
from ai_ops.config import Settings
from ai_ops.persistence.database import Database
from ai_ops.tools.base import Tool, ToolMetadata
from ai_ops.tools.executor import ToolExecutor
from ai_ops.tools.registry import ToolRegistry

pytestmark = pytest.mark.integration


class EmptyInput(BaseModel):
    pass


class RequiredOutput(BaseModel):
    value: int


class FaultTool(Tool):
    input_model = EmptyInput
    output_model = RequiredOutput

    def __init__(self, failure: str) -> None:
        self.failure = failure
        self.metadata = ToolMetadata(
            name="fault",
            description="Injected fault",
            timeout_seconds=0.001 if failure == "TIMEOUT" else 2,
            approval_required=failure == "PERMISSION_DENIED",
        )

    async def execute(self, arguments: BaseModel) -> object:
        if self.failure == "TIMEOUT":
            await asyncio.sleep(10)
        if self.failure == "INTERNAL_ERROR":
            raise RuntimeError("Hidden internal diagnostic")
        return {"invalid": True}


async def test_catalog_publishes_read_and_simulator_write_contracts(
    client: AsyncClient,
) -> None:
    response = await client.get("/tools")
    assert response.status_code == 200
    definitions = response.json()
    assert {
        item["metadata"]["name"]: item["metadata"]["permission_level"]
        for item in definitions
    } == {
        "get_service_health": "READ",
        "search_logs": "READ",
        "get_recent_deployments": "READ",
        "restart_service": "WRITE_LOW_RISK",
        "rollback_deployment": "WRITE_HIGH_RISK",
    }
    assert all("properties" in item["input_schema"] for item in definitions)


async def test_execution_is_committed_and_survives_new_application(
    client: AsyncClient, database_url: str
) -> None:
    response = await client.post(
        "/tools/get_service_health/execute",
        json={"arguments": {"service_name": "checkout-api"}},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "SUCCEEDED"
    assert result["output"]["status"] == "degraded"
    assert result["policy_decision"]["outcome"] == "ALLOW"
    database = Database(database_url)
    app = create_app(settings=Settings(database_url=database_url), database=database)
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as fresh:
            saved = await fresh.get(response.headers["location"])
            assert saved.json() == result
    connection_database = Database(database_url)
    try:
        async with connection_database.engine.connect() as connection:
            assert await connection.scalar(
                text("SELECT arguments_json FROM tool_executions")
            ) == {"service_name": "checkout-api"}
    finally:
        await connection_database.dispose()


@pytest.mark.parametrize(
    ("name", "arguments", "status", "code"),
    [
        ("missing", {}, 404, "UNKNOWN_TOOL"),
        ("get_service_health", {}, 422, "INVALID_ARGUMENTS"),
        ("get_service_health", {"service_name": "missing"}, 404, "SERVICE_NOT_FOUND"),
        (
            "get_service_health",
            {"service_name": "checkout-api", "permission_level": "ADMIN"},
            422,
            "INVALID_ARGUMENTS",
        ),
    ],
)
async def test_failed_executions_are_persisted(
    client: AsyncClient, name: str, arguments: dict[str, object], status: int, code: str
) -> None:
    response = await client.post(
        f"/tools/{name}/execute", json={"arguments": arguments}
    )
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    saved = await client.get(response.headers["location"])
    assert saved.status_code == 200
    assert saved.json() == response.json()


async def test_execution_lookup_and_invalid_request_envelopes(
    client: AsyncClient,
) -> None:
    assert (await client.get(f"/tool-executions/{uuid4()}")).status_code == 404
    assert (await client.get("/tool-executions/invalid")).status_code == 422
    response = await client.post(
        "/tools/get_service_health/execute",
        json={"arguments": {"service_name": "checkout-api"}, "approval": True},
    )
    assert response.status_code == 422


async def test_direct_rollback_records_required_approval_without_mutation(
    client: AsyncClient,
) -> None:
    response = await client.post(
        "/tools/rollback_deployment/execute",
        json={"arguments": {"service_name": "checkout-api", "target_version": "v41"}},
    )
    assert response.status_code == 403
    result = response.json()
    assert result["policy_decision"]["outcome"] == "REQUIRE_APPROVAL"
    assert result["output"] is None
    assert (await client.get(response.headers["location"])).json() == result

    spoofed = await client.post(
        "/tools/rollback_deployment/execute",
        json={
            "arguments": {
                "service_name": "checkout-api",
                "target_version": "v41",
                "approved": True,
            }
        },
    )
    assert spoofed.status_code == 422
    assert spoofed.json()["error"]["code"] == "INVALID_ARGUMENTS"

    deployments = await client.post(
        "/tools/get_recent_deployments/execute",
        json={"arguments": {"service_name": "checkout-api"}},
    )
    assert [
        item["version"]
        for item in deployments.json()["output"]["deployments"]
        if item["status"] == "active"
    ] == ["v42"]


async def test_search_and_deployments_are_executable_through_http(
    client: AsyncClient,
) -> None:
    logs = await client.post(
        "/tools/search_logs/execute",
        json={
            "arguments": {
                "service_name": "checkout-api",
                "query": "timeout",
                "start_time": "2026-11-12T08:00:00Z",
                "end_time": "2026-11-12T08:10:00Z",
            }
        },
    )
    assert logs.status_code == 200
    assert logs.json()["output"]["count"] == 2
    deployments = await client.post(
        "/tools/get_recent_deployments/execute",
        json={"arguments": {"service_name": "checkout-api", "limit": 1}},
    )
    assert deployments.status_code == 200
    assert deployments.json()["output"]["deployments"][0]["version"] == "v42"


@pytest.mark.parametrize(
    ("code", "http_status"),
    [
        ("TIMEOUT", 504),
        ("INTERNAL_ERROR", 502),
        ("INVALID_OUTPUT", 502),
        ("PERMISSION_DENIED", 403),
    ],
)
async def test_executor_failures_are_translated_and_recorded(
    database_url: str, code: str, http_status: int
) -> None:
    database = Database(database_url)
    app = create_app(settings=Settings(database_url=database_url), database=database)
    registry = ToolRegistry()
    registry.register(FaultTool(code))
    app.state.tool_executor = ToolExecutor(registry)
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post("/tools/fault/execute", json={"arguments": {}})
            assert response.status_code == http_status
            assert response.json()["error"]["code"] == code
            assert "Hidden" not in response.text
            persisted = await client.get(response.headers["location"])
            assert persisted.json() == response.json()
