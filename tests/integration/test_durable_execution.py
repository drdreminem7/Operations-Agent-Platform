import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import TypedDict, Unpack
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.agent.decisions import DeterministicDecisionProvider
from ai_ops.agent.engine import AgentEngine
from ai_ops.api.app import create_app
from ai_ops.config import Settings
from ai_ops.domain.approvals import ApprovalGrant
from ai_ops.domain.runs import AgentContext, AgentDecision, RunState
from ai_ops.persistence.database import Database
from ai_ops.persistence.models import AgentRun, RunStep, SimulatorService
from ai_ops.persistence.repositories.tool_executions import ToolExecutionRepository
from ai_ops.tools.base import ToolResult
from ai_ops.tools.executor import ToolExecutor
from ai_ops.tools.implementations.operations import GetServiceHealth
from ai_ops.tools.implementations.remediation import RollbackDeployment
from tests.integration.test_approvals import (
    active_deployment,
    saved_run,
    step,
    waiting_run,
)
from tests.integration.test_runs import advance, create_run

pytestmark = pytest.mark.integration


class ExecutionOptions(TypedDict, total=False):
    incident_service: str | None
    run_id: UUID | None
    approval: ApprovalGrant | None
    session: AsyncSession | None


@asynccontextmanager
async def fresh_client(
    database_url: str, *, allow_restart: bool = False
) -> AsyncIterator[AsyncClient]:
    database = Database(database_url)
    settings = Settings(
        database_url=database_url,
        model_provider="mock",
        openai_api_key=None,
        allow_low_risk_writes=allow_restart,
    )
    app = create_app(settings=settings, database=database)
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client


async def ready_to_rollback(
    client: AsyncClient,
) -> tuple[dict[str, object], dict[str, object]]:
    run, approval = await waiting_run(client)
    assert (
        await client.post(f"/approvals/{approval['id']}/approve")
    ).status_code == 200
    run = await advance(client, await saved_run(client, run))
    assert run["current_state"] == "EXECUTING"
    return run, approval


async def last_action(client: AsyncClient, run: dict[str, object]) -> dict[str, object]:
    response = await client.get(f"/runs/{run['id']}/action-executions")
    assert response.status_code == 200
    return dict(response.json()[-1])


async def service_revision(database_url: str) -> int:
    database = Database(database_url)
    try:
        async with database.session_factory() as session:
            stored = await session.get(SimulatorService, "checkout-api")
            assert stored is not None
            return int(str(stored.snapshot_json["revision"]))
    finally:
        await database.dispose()


@pytest.mark.parametrize("fault_at", ["before_tool", "inside_tool", "before_result"])
async def test_incomplete_rollback_retries_with_same_id_and_applies_once(
    database_url: str, monkeypatch: pytest.MonkeyPatch, fault_at: str
) -> None:
    async with fresh_client(database_url) as client:
        run, _ = await ready_to_rollback(client)
        invoke = ToolExecutor.execute
        rollback = RollbackDeployment.execute

        async def fail_dispatch(
            executor: ToolExecutor,
            name: str,
            arguments: dict[str, object],
            **options: Unpack[ExecutionOptions],
        ) -> ToolResult:
            if fault_at == "before_result":
                await invoke(executor, name, arguments, **options)
            raise asyncio.CancelledError()

        async def fail_inside(
            tool: RollbackDeployment,
            arguments: BaseModel,
            *,
            session: AsyncSession | None = None,
            expected_version: str | None = None,
        ) -> object:
            await rollback(
                tool, arguments, session=session, expected_version=expected_version
            )
            assert session is not None
            await session.flush()
            raise asyncio.CancelledError()

        with monkeypatch.context() as patch:
            if fault_at == "inside_tool":
                patch.setattr(RollbackDeployment, "execute", fail_inside)
            else:
                patch.setattr(ToolExecutor, "execute", fail_dispatch)
            with pytest.raises(asyncio.CancelledError):
                await step(client, run)
        interrupted = await last_action(client, run)
        assert interrupted["status"] == "STARTED"
        assert interrupted["attempts"] == 1
        assert interrupted["result_json"] is None
        assert await active_deployment(client) == "v42"

    async with fresh_client(database_url) as client:
        assert await saved_run(client, run) == run
        resumed = await advance(client, run)
        assert resumed["current_state"] == "VERIFY"
        completed = await last_action(client, run)
        assert completed["id"] == interrupted["id"]
        assert completed["attempts"] == 2
        assert completed["status"] == "SUCCEEDED"
        assert await active_deployment(client) == "v41"
        assert await service_revision(database_url) == 1


@pytest.mark.parametrize("fault_at", ["state_transition", "history_write"])
async def test_committed_rollback_replays_result_after_restart(
    database_url: str, monkeypatch: pytest.MonkeyPatch, fault_at: str
) -> None:
    async with fresh_client(database_url) as client:
        run, approval = await ready_to_rollback(client)
        transition = AgentEngine._transition

        async def fail_transition(
            engine: AgentEngine,
            current: AgentRun,
            after: RunState,
            reason: str,
            step_type: str,
            payload: dict[str, object],
        ) -> RunStep:
            await transition(engine, current, after, reason, step_type, payload)
            raise RuntimeError("Interrupted finalization")

        async def fail_history(
            repository: ToolExecutionRepository,
            arguments: dict[str, object],
            result: ToolResult,
            run_id: UUID | None = None,
            step_id: UUID | None = None,
        ) -> None:
            await record(repository, arguments, result, run_id, step_id)
            raise RuntimeError("Interrupted finalization")

        record = ToolExecutionRepository.record
        with monkeypatch.context() as patch:
            if fault_at == "state_transition":
                patch.setattr(AgentEngine, "_transition", fail_transition)
            else:
                patch.setattr(ToolExecutionRepository, "record", fail_history)
            with pytest.raises(RuntimeError, match="Interrupted finalization"):
                await step(client, run)
        stored = await last_action(client, run)
        assert stored["status"] == "SUCCEEDED"
        assert stored["attempts"] == 1
        assert await saved_run(client, run) == run
        assert (await client.get(f"/approvals/{approval['id']}")).json()[
            "status"
        ] == "APPROVED"
        assert (await client.get(f"/tool-executions/{stored['id']}")).status_code == 404
        assert await active_deployment(client) == "v41"

    async with fresh_client(database_url) as client:
        assert await active_deployment(client) == "v41"
        resumed = await advance(client, run)
        assert resumed["current_state"] == "VERIFY"
        assert await last_action(client, run) == stored
        assert (await client.get(f"/tool-executions/{stored['id']}")).json() == stored[
            "result_json"
        ]
        assert (await client.get(f"/approvals/{approval['id']}")).json()[
            "status"
        ] == "CONSUMED"
        assert (await step(client, run)).status_code == 409
        assert (await advance(client, resumed))["current_state"] == "RESOLVED"
        assert await service_revision(database_url) == 1


async def test_interrupted_restart_stops_for_review(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def choose_restart(
        provider: DeterministicDecisionProvider, context: AgentContext
    ) -> AgentDecision:
        return AgentDecision(
            decision_type="CALL_TOOL",
            reason="Exercise non-idempotent execution",
            tool_name="restart_service",
            tool_arguments={"service_name": context.incident.service},
        )

    async def interrupt(
        executor: ToolExecutor,
        name: str,
        arguments: dict[str, object],
        **options: Unpack[ExecutionOptions],
    ) -> ToolResult:
        raise asyncio.CancelledError()

    monkeypatch.setattr(DeterministicDecisionProvider, "decide", choose_restart)
    async with fresh_client(database_url, allow_restart=True) as client:
        run = await create_run(client)
        for _ in range(5):
            run = await advance(client, run)
        with monkeypatch.context() as patch:
            patch.setattr(ToolExecutor, "execute", interrupt)
            with pytest.raises(asyncio.CancelledError):
                await step(client, run)
    async with fresh_client(database_url, allow_restart=True) as client:
        resumed = await advance(client, run)
        assert resumed["current_state"] == "ESCALATED"
        result = await last_action(client, run)
        assert result["status"] == "IN_DOUBT"
        assert result["attempts"] == 1
        assert (await step(client, run)).status_code == 409
        assert await active_deployment(client) == "v42"
        assert await service_revision(database_url) == 0


async def test_timeout_is_retryable_until_attempt_limit(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def timeout(
        tool: GetServiceHealth,
        arguments: BaseModel,
        *,
        session: AsyncSession | None = None,
    ) -> object:
        raise TimeoutError()

    monkeypatch.setattr(GetServiceHealth, "execute", timeout)
    run = await create_run(client)
    for _ in range(5):
        run = await advance(client, run)
    for attempts in (1, 2):
        assert (await step(client, run)).status_code == 503
        result = await last_action(client, run)
        assert result["status"] == "RETRYABLE"
        assert result["attempts"] == attempts
        assert await saved_run(client, run) == run
    run = await advance(client, run)
    assert run["current_state"] == "VERIFY"
    result = await last_action(client, run)
    assert result["status"] == "FAILED"
    assert result["attempts"] == 3
    assert (await advance(client, run))["current_state"] == "FAILED"


async def test_lost_response_after_commit_cannot_duplicate_rollback(
    client: AsyncClient, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, _ = await ready_to_rollback(client)
    commit_step = AgentEngine.step

    async def lose_response(
        engine: AgentEngine, run_id: UUID, expected_sequence_number: int
    ) -> AgentRun:
        await commit_step(engine, run_id, expected_sequence_number)
        raise RuntimeError("Response delivery interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(AgentEngine, "step", lose_response)
        with pytest.raises(RuntimeError, match="Response delivery interrupted"):
            await step(client, run)
    assert (await step(client, run)).status_code == 409
    latest = await saved_run(client, run)
    assert latest["current_state"] == "VERIFY"
    stored = await last_action(client, run)
    assert stored["attempts"] == 1
    assert (await client.get(f"/tool-executions/{stored['id']}")).status_code == 200
    assert await service_revision(database_url) == 1
