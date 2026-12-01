import asyncio
from uuid import uuid4

import pytest
from httpx import AsyncClient, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.persistence.database import Database
from ai_ops.simulator.environment import ServiceHealth
from ai_ops.tools.base import ToolErrorCode, ToolExecutionError
from ai_ops.tools.implementations.operations import GetServiceHealth
from tests.integration.test_runs import advance, create_run, finish

pytestmark = pytest.mark.integration


async def waiting_run(
    client: AsyncClient,
) -> tuple[dict[str, object], dict[str, object]]:
    run = await finish(client, await create_run(client))
    assert run["current_state"] == "AWAITING_APPROVAL"
    pending = await client.get("/approvals/pending")
    matching = [item for item in pending.json() if item["run_id"] == run["id"]]
    assert len(matching) == 1
    return run, dict(matching[0])


async def saved_run(client: AsyncClient, run: dict[str, object]) -> dict[str, object]:
    return dict((await client.get(f"/runs/{run['id']}")).json())


async def step(client: AsyncClient, run: dict[str, object]) -> Response:
    return await client.post(
        f"/runs/{run['id']}/step",
        json={"expected_sequence_number": run["sequence_number"]},
    )


async def active_deployment(client: AsyncClient) -> str:
    response = await client.post(
        "/tools/get_recent_deployments/execute",
        json={"arguments": {"service_name": "checkout-api"}},
    )
    assert response.status_code == 200
    return str(
        next(
            item["version"]
            for item in response.json()["output"]["deployments"]
            if item["status"] == "active"
        )
    )


async def test_approved_rollback_resolves_only_after_recorded_health_check(
    client: AsyncClient,
) -> None:
    run, approval = await waiting_run(client)
    approval_path = f"/approvals/{approval['id']}"
    assert approval["status"] == "PENDING"
    assert approval["tool_name"] == "rollback_deployment"
    assert approval["arguments_json"] == {
        "service_name": "checkout-api",
        "target_version": "v41",
    }
    assert len(str(approval["action_hash"])) == 64
    assert (await step(client, run)).status_code == 409
    assert (await client.get("/approvals/pending")).json() == [approval]
    assert await active_deployment(client) == "v42"

    blocked = await client.post(
        "/tools/rollback_deployment/execute",
        json={"arguments": approval["arguments_json"]},
    )
    assert blocked.status_code == 403

    approved = await client.post(f"{approval_path}/approve")
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"
    assert await active_deployment(client) == "v42"
    assert (await client.get("/approvals/pending")).json() == []
    ready = await advance(client, await saved_run(client, run))
    assert ready["current_state"] == "EXECUTING"
    responses = await asyncio.gather(step(client, ready), step(client, ready))
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert await active_deployment(client) == "v41"
    assert (await saved_run(client, run))["current_state"] == "VERIFY"
    incident = await client.get(f"/incidents/{run['incident_id']}")
    assert incident.json()["status"] == "OPEN"
    stored = (await client.get(approval_path)).json()
    assert stored["status"] == "CONSUMED"
    assert stored["consumed_at"] is not None
    assert stored["action_hash"] == approval["action_hash"]
    assert (await client.post(f"{approval_path}/approve")).status_code == 409
    assert (await client.post(f"{approval_path}/deny")).status_code == 409

    run = await advance(client, await saved_run(client, run))
    assert run["current_state"] == "RESOLVED"
    assert run["status"] == "SUCCEEDED"
    assert (await client.get(f"/incidents/{run['incident_id']}")).json()[
        "status"
    ] == "RESOLVED"
    history = (await client.get(f"/runs/{run['id']}/steps")).json()
    rollbacks = [
        item
        for item in history
        if item["step_type"] == "TOOL_EXECUTED"
        and item["payload_json"]["tool_result"]["tool_name"] == "rollback_deployment"
    ]
    assert len(rollbacks) == 1
    assert rollbacks[0]["payload_json"]["approval_id"] == approval["id"]
    assert (
        rollbacks[0]["payload_json"]["tool_result"]["output"]["active_version"] == "v41"
    )
    verification = history[-1]
    assert verification["step_type"] == "RECOVERY_CHECKED"
    assert verification["state_before"] == "VERIFY"
    assert verification["state_after"] == "RESOLVED"
    result = verification["payload_json"]["tool_result"]
    assert result["tool_name"] == "get_service_health"
    assert result["output"]["status"] == "healthy"
    assert result["output"]["latency_p95_ms"] == 120
    assert result["output"]["error_rate"] == 0.001
    assert run["finished_at"] is not None
    assert (
        verification["payload_json"]["rollback_execution_id"]
        == (rollbacks[0]["payload_json"]["tool_result"]["execution_id"])
    )
    assert (
        await client.get(f"/tool-executions/{result['execution_id']}")
    ).json() == result
    calls = (await client.get(f"/runs/{run['id']}/model-calls")).json()
    assert len(calls) == 4


async def approved_run_at_verify(client: AsyncClient) -> dict[str, object]:
    run, approval = await waiting_run(client)
    assert (
        await client.post(f"/approvals/{approval['id']}/approve")
    ).status_code == 200
    run = await advance(client, await saved_run(client, run))
    run = await advance(client, run)
    assert run["current_state"] == "VERIFY"
    return run


@pytest.mark.parametrize(
    ("read_fails", "expected_state"),
    [(False, "ESCALATED"), (True, "FAILED")],
)
async def test_rollback_without_verified_recovery_leaves_incident_open(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    read_fails: bool,
    expected_state: str,
) -> None:
    run = await approved_run_at_verify(client)
    original = GetServiceHealth.execute

    async def check(
        tool: GetServiceHealth,
        arguments: BaseModel,
        *,
        session: AsyncSession | None = None,
    ) -> object:
        if read_fails:
            raise ToolExecutionError(
                ToolErrorCode.INTERNAL_ERROR, "Unavailable evidence"
            )
        current = ServiceHealth.model_validate(
            await original(tool, arguments, session=session)
        )
        return current.model_copy(
            update={"status": "degraded", "healthy_instances": 2, "error_rate": 0.12}
        )

    monkeypatch.setattr(GetServiceHealth, "execute", check)
    run = await advance(client, run)
    assert run["current_state"] == expected_state
    incident = await client.get(f"/incidents/{run['incident_id']}")
    assert incident.json()["status"] == "OPEN"
    history = (await client.get(f"/runs/{run['id']}/steps")).json()
    assert history[-1]["step_type"] == "RECOVERY_CHECKED"
    result = history[-1]["payload_json"]["tool_result"]
    assert result["status"] == ("FAILED" if read_fails else "SUCCEEDED")


async def test_verified_recovery_does_not_close_reassigned_incident(
    client: AsyncClient,
) -> None:
    run = await approved_run_at_verify(client)
    incident_path = f"/incidents/{run['incident_id']}"
    response = await client.patch(incident_path, json={"service": "payment-service"})
    assert response.status_code == 200
    run = await advance(client, run)
    assert run["current_state"] == "ESCALATED"
    assert "incident scope changed" in str(run["summary"])
    incident = (await client.get(incident_path)).json()
    assert incident["status"] == "OPEN"
    assert incident["service"] == "payment-service"


async def test_denial_ends_the_run_and_rejects_reopening(client: AsyncClient) -> None:
    run, approval = await waiting_run(client)
    approval_path = f"/approvals/{approval['id']}"
    denied = await client.post(f"{approval_path}/deny")
    assert denied.status_code == 200
    assert denied.json()["status"] == "DENIED"
    run = await saved_run(client, run)
    assert run["status"] == "ESCALATED"
    assert run["pending_decision"] is None
    assert (await step(client, run)).status_code == 409
    assert (await client.post(f"{approval_path}/approve")).status_code == 409
    assert (await client.get("/approvals/pending")).json() == []
    assert await active_deployment(client) == "v42"
    assert (await client.get(f"/approvals/{uuid4()}")).status_code == 404


async def test_concurrent_operator_decisions_have_one_winner(
    client: AsyncClient,
) -> None:
    run, approval = await waiting_run(client)
    responses = await asyncio.gather(
        client.post(f"/approvals/{approval['id']}/approve"),
        client.post(f"/approvals/{approval['id']}/deny"),
    )
    assert sorted(response.status_code for response in responses) == [200, 409]
    history = (await client.get(f"/runs/{run['id']}/steps")).json()
    assert [
        item["step_type"]
        for item in history
        if item["step_type"] in {"APPROVAL_GRANTED", "APPROVAL_DENIED"}
    ] in [["APPROVAL_GRANTED"], ["APPROVAL_DENIED"]]


@pytest.mark.parametrize("after_approval", [False, True])
async def test_expiry_blocks_tool_and_removes_pending_request(
    client: AsyncClient, database_url: str, after_approval: bool
) -> None:
    run, approval = await waiting_run(client)
    approval_path = f"/approvals/{approval['id']}"
    if after_approval:
        assert (await client.post(f"{approval_path}/approve")).status_code == 200
        run = await advance(client, await saved_run(client, run))
    database = Database(database_url)
    try:
        async with database.engine.begin() as connection:
            await connection.execute(
                text(
                    "UPDATE approval_requests "
                    "SET requested_at = now() - interval '2h', "
                    "expires_at = now() - interval '1h'"
                )
            )
    finally:
        await database.dispose()

    assert (await client.get("/approvals/pending")).json() == []
    assert (await client.post(f"{approval_path}/approve")).status_code == 409
    run = await advance(client, run)
    assert run["status"] == "ESCALATED"
    assert run["summary"] == "Approval expired"
    assert (await client.get(approval_path)).json()["status"] == "EXPIRED"
    assert await active_deployment(client) == "v42"


async def test_changing_target_after_approval_blocks_execution(
    client: AsyncClient, database_url: str
) -> None:
    run, approval = await waiting_run(client)
    approval_path = f"/approvals/{approval['id']}"
    assert (await client.post(f"{approval_path}/approve")).status_code == 200
    run = await advance(client, await saved_run(client, run))
    database = Database(database_url)
    try:
        async with database.engine.begin() as connection:
            await connection.execute(
                text(
                    "UPDATE agent_runs SET pending_decision_json = jsonb_set("
                    "pending_decision_json, '{tool_arguments,target_version}', "
                    "to_jsonb(CAST(:version AS text)))"
                ),
                {"version": "v42"},
            )
    finally:
        await database.dispose()
    run = await advance(client, run)
    assert "APPROVAL_MISMATCH" in str(run["summary"])
    assert (await client.get(approval_path)).json()["status"] == "INVALIDATED"
    assert await active_deployment(client) == "v42"


async def test_second_approval_cannot_use_old_simulator_revision(
    client: AsyncClient,
) -> None:
    first, first_approval = await waiting_run(client)
    second, second_approval = await waiting_run(client)
    for approval in (first_approval, second_approval):
        assert (
            await client.post(f"/approvals/{approval['id']}/approve")
        ).status_code == 200
    first = await advance(client, await saved_run(client, first))
    assert (await advance(client, first))["current_state"] == "VERIFY"
    second = await advance(client, await saved_run(client, second))
    blocked = await advance(client, second)
    assert "APPROVAL_STALE" in str(blocked["summary"])
    record = await client.get(f"/approvals/{second_approval['id']}")
    assert record.json()["status"] == "INVALIDATED"
    assert await active_deployment(client) == "v41"


async def test_budget_does_not_open_an_unusable_approval(client: AsyncClient) -> None:
    run = await finish(client, await create_run(client, max_steps=20))
    assert run["status"] == "ESCALATED"
    assert "budget" in str(run["summary"])
    assert (await client.get("/approvals/pending")).json() == []
