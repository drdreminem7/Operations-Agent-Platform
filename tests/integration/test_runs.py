import asyncio
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from ai_ops.agent.decisions import DeterministicDecisionProvider
from ai_ops.api.app import create_app
from ai_ops.config import Settings
from ai_ops.domain.runs import AgentContext, AgentDecision
from ai_ops.persistence.database import Database
from ai_ops.persistence.repositories.tool_executions import ToolExecutionRepository
from ai_ops.tools.base import ToolResult

pytestmark = pytest.mark.integration


async def create_run(
    client: AsyncClient, service: str = "checkout-api", max_steps: int = 30
) -> dict[str, object]:
    incident = await client.post(
        "/incidents",
        json={
            "title": "Latency after deployment",
            "service": service,
            "severity": "SEV2",
            "description": "Latency increased",
            "started_at": "2026-11-12T08:00:00Z",
        },
    )
    assert incident.status_code == 201
    response = await client.post(
        f"/incidents/{incident.json()['id']}/runs", json={"max_steps": max_steps}
    )
    assert response.status_code == 201
    return dict(response.json())


async def advance(client: AsyncClient, run: dict[str, object]) -> dict[str, object]:
    response = await client.post(
        f"/runs/{run['id']}/step",
        json={"expected_sequence_number": run["sequence_number"]},
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def finish(client: AsyncClient, run: dict[str, object]) -> dict[str, object]:
    for _ in range(100):
        if run["status"] != "ACTIVE" or run["current_state"] == "AWAITING_APPROVAL":
            return run
        run = await advance(client, run)
    pytest.fail("Run did not terminate within its allowed budget")


async def test_degraded_run_has_reconstructable_history_and_linked_tool_records(
    client: AsyncClient, database_url: str
) -> None:
    run = await finish(client, await create_run(client))
    assert run["current_state"] == "AWAITING_APPROVAL"
    assert "v42" in str(run["pending_decision"])
    assert run["finished_at"] is None
    steps = (await client.get(f"/runs/{run['id']}/steps")).json()
    assert len(steps) == int(str(run["sequence_number"])) + 1
    assert [item["sequence_number"] for item in steps] == list(range(len(steps)))
    assert steps[0]["state_before"] is None
    for before, after in zip(steps, steps[1:], strict=False):
        assert before["state_after"] == after["state_before"]
    tool_steps = [item for item in steps if item["step_type"] == "TOOL_EXECUTED"]
    assert [
        item["payload_json"]["tool_result"]["tool_name"] for item in tool_steps
    ] == ["get_service_health", "get_recent_deployments", "search_logs"]
    for step in tool_steps:
        result = step["payload_json"]["tool_result"]
        assert (
            await client.get(f"/tool-executions/{result['execution_id']}")
        ).json() == result
    database = Database(database_url)
    try:
        async with database.engine.connect() as connection:
            assert (
                await connection.scalar(
                    text(
                        "SELECT count(*) FROM tool_executions te "
                        "JOIN run_steps rs ON te.step_id=rs.id "
                        "WHERE te.run_id=:run_id AND rs.run_id=te.run_id"
                    ),
                    {"run_id": UUID(str(run["id"]))},
                )
                == 3
            )
    finally:
        await database.dispose()
    assert (
        await client.post(
            f"/runs/{run['id']}/step",
            json={"expected_sequence_number": run["sequence_number"]},
        )
    ).status_code == 409


async def test_healthy_run_resolves_after_one_health_read(client: AsyncClient) -> None:
    run = await finish(client, await create_run(client, "payment-service"))
    assert run["status"] == "SUCCEEDED"
    assert run["current_state"] == "RESOLVED"
    steps = (await client.get(f"/runs/{run['id']}/steps")).json()
    assert len([step for step in steps if step["step_type"] == "TOOL_EXECUTED"]) == 1


async def test_missing_simulator_service_fails_with_persisted_tool_error(
    client: AsyncClient,
) -> None:
    run = await finish(client, await create_run(client, "unknown-service"))
    assert run["status"] == "FAILED"
    assert "SERVICE_NOT_FOUND" in str(run["summary"])
    assert run["pending_decision"] is None


async def test_step_budget_escalates_without_exceeding_limit(
    client: AsyncClient,
) -> None:
    run = await finish(client, await create_run(client, max_steps=3))
    assert run["sequence_number"] == 3
    assert run["status"] == "ESCALATED"
    assert run["summary"] == "Step budget exhausted"


async def test_pending_action_survives_new_application_and_incident_edits(
    client: AsyncClient, database_url: str
) -> None:
    run = await create_run(client)
    for _ in range(5):
        run = await advance(client, run)
    assert run["current_state"] == "EXECUTING"
    assert (
        await client.patch(
            f"/incidents/{run['incident_id']}", json={"service": "payment-service"}
        )
    ).status_code == 200
    database = Database(database_url)
    app = create_app(settings=Settings(database_url=database_url), database=database)
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://new"
        ) as fresh:
            stored = (await fresh.get(f"/runs/{run['id']}")).json()
            assert stored == run
            updated = await advance(fresh, stored)
            assert updated["current_state"] == "VERIFY"
            final = await finish(fresh, updated)
            assert final["current_state"] == "AWAITING_APPROVAL"
            assert "v42" in str(final["pending_decision"])


@pytest.mark.parametrize("initial_sequence", [0, 5])
async def test_concurrent_duplicate_steps_advance_exactly_once(
    client: AsyncClient,
    initial_sequence: int,
) -> None:
    run = await create_run(client)
    for _ in range(initial_sequence):
        run = await advance(client, run)
    path = f"/runs/{run['id']}/step"
    responses = await asyncio.gather(
        *(
            client.post(path, json={"expected_sequence_number": initial_sequence})
            for _ in range(2)
        )
    )
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert (await client.get(f"/runs/{run['id']}")).json()[
        "sequence_number"
    ] == initial_sequence + 1
    steps = (await client.get(f"/runs/{run['id']}/steps")).json()
    assert len(steps) == initial_sequence + 2
    assert len([step for step in steps if step["step_type"] == "TOOL_EXECUTED"]) == (
        1 if initial_sequence else 0
    )


async def test_step_failure_rolls_back_transition_and_tool_record(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, database_url: str
) -> None:
    run = await create_run(client)
    for _ in range(5):
        run = await advance(client, run)
    original = ToolExecutionRepository.record

    async def fail_record(
        repository: ToolExecutionRepository,
        arguments: dict[str, object],
        result: ToolResult,
        run_id: UUID | None = None,
        step_id: UUID | None = None,
    ) -> None:
        await original(repository, arguments, result, run_id, step_id)
        raise RuntimeError("Injected persistence failure")

    monkeypatch.setattr(ToolExecutionRepository, "record", fail_record)
    with pytest.raises(RuntimeError, match="Injected persistence"):
        await advance(client, run)
    assert (await client.get(f"/runs/{run['id']}")).json() == run
    database = Database(database_url)
    try:
        async with database.engine.connect() as connection:
            assert (
                await connection.scalar(text("SELECT count(*) FROM tool_executions"))
                == 0
            )
    finally:
        await database.dispose()
    monkeypatch.setattr(ToolExecutionRepository, "record", original)
    updated = await advance(client, run)
    assert updated["current_state"] == "VERIFY"


async def test_provider_failure_ends_run_without_leaking_exception(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_decision(
        self: DeterministicDecisionProvider, context: AgentContext
    ) -> AgentDecision:
        raise RuntimeError("Secret diagnostics")

    monkeypatch.setattr(DeterministicDecisionProvider, "decide", fail_decision)
    run = await finish(client, await create_run(client))
    assert run["status"] == "FAILED"
    assert "Secret" not in str(run)


async def test_missing_runs_and_invalid_inputs(client: AsyncClient) -> None:
    missing = uuid4()
    assert (await client.post(f"/incidents/{missing}/runs", json={})).status_code == 404
    assert (await client.get(f"/runs/{missing}")).status_code == 404
    assert (await client.get(f"/runs/{missing}/steps")).status_code == 404
    assert (
        await client.post(f"/runs/{missing}/step", json={"expected_sequence_number": 0})
    ).status_code == 404
    run = await create_run(client)
    for body in [
        {},
        {"expected_sequence_number": -1},
        {"expected_sequence_number": True},
        {"expected_sequence_number": 0, "state": "RESOLVED"},
    ]:
        assert (
            await client.post(f"/runs/{run['id']}/step", json=body)
        ).status_code == 422
    for budget in [0, 101, True]:
        assert (
            await client.post(
                f"/incidents/{run['incident_id']}/runs", json={"max_steps": budget}
            )
        ).status_code == 422
