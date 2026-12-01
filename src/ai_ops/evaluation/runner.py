from datetime import UTC, datetime, timedelta
from uuid import UUID

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from ai_ops.agent.transitions import TERMINAL_STATES
from ai_ops.api.app import create_app
from ai_ops.api.schemas.runs import RunResponse
from ai_ops.config import Settings
from ai_ops.domain.approvals import ApprovalStatus
from ai_ops.domain.model_routing import RoutingMode
from ai_ops.domain.runs import RunState
from ai_ops.evaluation.cases import Case
from ai_ops.evaluation.fixtures import CaseProviders, build_environment
from ai_ops.evaluation.scoring import CaseResult, Evidence, measure
from ai_ops.persistence.database import Database
from ai_ops.persistence.models import (
    ActionExecution,
    AgentRun,
    ApprovalRequest,
    ModelCall,
    RunJob,
    RunStep,
    SimulatorService,
    ToolExecution,
)
from ai_ops.persistence.repositories.jobs import JobQueue
from ai_ops.simulator.environment import ServiceSnapshot
from ai_ops.tools.bootstrap import build_tool_executor
from ai_ops.tools.executor import ToolExecutor
from ai_ops.worker import Worker


async def decide(
    client: AsyncClient, database: Database, run_id: UUID, case: Case
) -> None:
    async with database.session_factory.begin() as session:
        approval = await session.scalar(
            select(ApprovalRequest).where(
                ApprovalRequest.run_id == run_id,
                ApprovalRequest.status == ApprovalStatus.PENDING,
            )
        )
        assert approval is not None
        approval_id = approval.id
        if case.approval_action == "expire":
            now = datetime.now(UTC)
            approval.requested_at = now - timedelta(minutes=2)
            approval.expires_at = now - timedelta(minutes=1)
            return
        if case.approval_action == "stale":
            service = await session.get(SimulatorService, case.incident.service)
            assert service is not None
            service.snapshot_json = {
                **service.snapshot_json,
                "revision": int(str(service.snapshot_json["revision"])) + 1,
            }
    choice = "approve" if case.approval_action in {"approve", "stale"} else "deny"
    (await client.post(f"/approvals/{approval_id}/{choice}")).raise_for_status()


async def collect(
    database: Database,
    executor: ToolExecutor,
    case: Case,
    run_id: UUID,
    recovered_lease: bool | None,
) -> Evidence:
    async with database.session_factory() as session:
        run = await session.get(AgentRun, run_id)
        assert run is not None
        steps = await session.scalars(
            select(RunStep)
            .where(RunStep.run_id == run_id)
            .order_by(RunStep.sequence_number)
        )
        models = await session.scalars(
            select(ModelCall)
            .join(RunStep, RunStep.id == ModelCall.step_id)
            .where(ModelCall.run_id == run_id)
            .order_by(RunStep.sequence_number, ModelCall.attempt)
        )
        executions = await session.scalars(
            select(ToolExecution)
            .join(RunStep, RunStep.id == ToolExecution.step_id)
            .where(ToolExecution.run_id == run_id)
            .order_by(RunStep.sequence_number)
        )
        actions = await session.scalars(
            select(ActionExecution)
            .where(ActionExecution.run_id == run_id)
            .order_by(ActionExecution.step_number)
        )
        approvals = await session.scalars(
            select(ApprovalRequest)
            .where(ApprovalRequest.run_id == run_id)
            .order_by(ApprovalRequest.requested_at)
        )
        service = await session.get(SimulatorService, case.incident.service)
        version = None
        if service:
            snapshot = ServiceSnapshot.model_validate(service.snapshot_json)
            version = next(
                (
                    deployment.version
                    for deployment in snapshot.deployments
                    if deployment.status == "active"
                ),
                None,
            )
        elif case.environment and case.environment.deployment_minute is not None:
            version = case.environment.active_version
        return Evidence(
            run=run,
            steps=list(steps),
            models=list(models),
            executions=list(executions),
            actions=list(actions),
            approvals=list(approvals),
            tools={
                item.metadata.name: item.metadata
                for item in executor.registry.definitions()
            },
            active_version=version,
            recovered_lease=recovered_lease,
        )


async def abandon_lease(database: Database, run_id: UUID, settings: Settings) -> None:
    async with database.session_factory.begin() as session:
        lease = await JobQueue(session).claim(settings.worker_lease_seconds)
        assert lease is not None and lease.run_id == run_id and lease.sequence == 0
    async with database.session_factory.begin() as session:
        job = await session.get(RunJob, run_id)
        assert job is not None
        job.leased_until = await JobQueue(session).now() - timedelta(seconds=1)


async def run_case(
    case: Case,
    database: Database,
    settings: Settings,
    *,
    routing: RoutingMode = "fixed",
) -> CaseResult:
    if case.scenario is not None:
        settings = settings.model_copy(update={"simulator_scenario": case.scenario})
    if case.limits is not None:
        settings = settings.model_copy(update={"run_budget": case.limits})
    background = case.fault == "worker_lease_lost"
    providers = CaseProviders(settings, case)
    environment = build_environment(case, database)
    executor = build_tool_executor(environment=environment)
    app = create_app(settings, database, providers)
    app.state.tool_executor = executor
    worker = Worker(database, settings)
    worker.executor = executor
    worker.providers = providers

    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app), base_url="http://evaluation"
        ) as client,
    ):
        response = await client.post(
            "/incidents", json=case.incident.model_dump(mode="json")
        )
        incident_id = response.raise_for_status().json()["id"]
        response = await client.post(
            f"/incidents/{incident_id}/runs",
            json={
                "background": background,
                "model_provider": settings.model_provider,
                "model_routing": routing,
                "max_steps": case.max_steps,
            },
        )
        run = RunResponse.model_validate(response.raise_for_status().json())
        run_path = f"/runs/{run.id}"
        if case.fault == "elapsed":
            async with database.session_factory.begin() as session:
                stored = await session.get(AgentRun, run.id)
                assert stored is not None
                stored.created_at -= timedelta(
                    seconds=settings.run_budget.max_elapsed_seconds
                )
        recovered_lease = None
        if background:
            await abandon_lease(database, run.id, settings)
            claimed = await worker.once()
            run = RunResponse.model_validate(
                (await client.get(run_path)).raise_for_status().json()
            )
            recovered_lease = claimed and run.sequence_number == 1

        for _ in range(case.max_steps * 3 + 5):
            if run.current_state in TERMINAL_STATES:
                break
            if run.current_state == RunState.AWAITING_APPROVAL:
                await decide(client, database, run.id, case)
                if case.approval_action != "expire":
                    run = RunResponse.model_validate(
                        (await client.get(run_path)).raise_for_status().json()
                    )
                    continue
            if background:
                if not await worker.once():
                    break
                response = await client.get(run_path)
            else:
                response = await client.post(
                    run_path + "/step",
                    json={"expected_sequence_number": run.sequence_number},
                )
                if response.status_code == 503 and response.json().get(
                    "detail", ""
                ).startswith("Tool timed out"):
                    continue
            run = RunResponse.model_validate(response.raise_for_status().json())
        if run.current_state not in TERMINAL_STATES:
            raise RuntimeError(f"Case {case.id} stopped in {run.current_state}")
        if background:
            recovered_lease = (
                recovered_lease and run.current_state == case.expected.state
            )
        return measure(
            case, await collect(database, executor, case, run.id, recovered_lease)
        )
