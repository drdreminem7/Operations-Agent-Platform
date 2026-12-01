from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from ai_ops.api.app import create_app
from ai_ops.config import Settings
from ai_ops.persistence.database import Database

OPERATOR_TOKEN = "operator-token-for-isolated-integration-tests"
APPROVER_TOKEN = "approver-token-for-isolated-integration-tests"
OPERATOR = {"Authorization": f"Bearer {OPERATOR_TOKEN}"}
APPROVER = {"Authorization": f"Bearer {APPROVER_TOKEN}"}


def test_deployed_api_requires_distinct_credentials() -> None:
    with pytest.raises(ValueError, match="Both operator and approver"):
        create_app(
            Settings(environment="production", operator_token=None, approver_token=None)
        )
    with pytest.raises(ValueError, match="tokens must be distinct"):
        create_app(
            Settings(
                operator_token=SecretStr(OPERATOR_TOKEN),
                approver_token=SecretStr(OPERATOR_TOKEN),
            )
        )


async def test_credentials_limits_and_validation(database_url: str) -> None:
    database = Database(database_url)
    app = create_app(
        Settings(
            database_url=database_url,
            environment="test",
            operator_token=SecretStr(OPERATOR_TOKEN),
            approver_token=SecretStr(APPROVER_TOKEN),
            max_request_bytes=1024,
        ),
        database,
    )

    async def oversized() -> AsyncIterator[bytes]:
        yield b"x" * 800
        yield b"x" * 800

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        assert (await client.get("/ready")).status_code == 200
        assert (await client.get("/metrics")).status_code == 401
        assert (await client.get("/tools")).status_code == 401
        assert (await client.get("/tools", headers=OPERATOR)).status_code == 200
        assert (
            await client.post(f"/approvals/{uuid4()}/approve", headers=OPERATOR)
        ).status_code == 403
        assert (
            await client.post("/incidents", headers=APPROVER, json={})
        ).status_code == 403
        assert (
            await client.post("/incidents", headers=OPERATOR, content=b"x" * 1100)
        ).status_code == 413
        assert (
            await client.post("/incidents", headers=OPERATOR, content=oversized())
        ).status_code == 413

        rejected = await client.post(
            "/incidents",
            headers=OPERATOR,
            json={"private-incident-marker": "sensitive"},
        )
        assert rejected.status_code == 422
        assert "private-incident-marker" not in rejected.text
        assert "sensitive" not in rejected.text
        assert rejected.headers["Cache-Control"] == "no-store"

        created = await client.post(
            "/incidents",
            headers=OPERATOR,
            json={
                "title": "Checkout rollback review",
                "service": "checkout-api",
                "severity": "SEV2",
                "description": "Check the latest release",
                "started_at": "2026-11-12T08:00:00Z",
            },
        )
        assert created.status_code == 201
        run = (
            (
                await client.post(
                    f"/incidents/{created.json()['id']}/runs",
                    headers=OPERATOR,
                    json={"model_provider": "mock"},
                )
            )
            .raise_for_status()
            .json()
        )
        for _ in range(19):
            response = await client.post(
                f"/runs/{run['id']}/step",
                headers=OPERATOR,
                json={"expected_sequence_number": run["sequence_number"]},
            )
            run = response.raise_for_status().json()
        assert run["current_state"] == "AWAITING_APPROVAL"
        pending = (
            (await client.get("/approvals/pending", headers=APPROVER))
            .raise_for_status()
            .json()
        )
        path = f"/approvals/{pending[0]['id']}/approve"
        assert (await client.post(path, headers=OPERATOR)).status_code == 403
        assert (await client.post(path, headers=APPROVER)).status_code == 200
        assert (await client.post(path, headers=APPROVER)).status_code == 409
        steps = (
            (await client.get(f"/runs/{run['id']}/steps", headers=OPERATOR))
            .raise_for_status()
            .json()
        )
        assert steps[-1]["payload_json"]["actor_role"] == "approver"
