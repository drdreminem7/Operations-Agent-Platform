from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select

from ai_ops.agent.engine import AgentEngine, RunConflictError, RunNotFoundError
from ai_ops.api.dependencies import ActionSessions
from ai_ops.api.routes.tools import Executor, Session
from ai_ops.api.schemas.runs import (
    ActionExecutionResponse,
    ModelCallResponse,
    RunAdvance,
    RunCreate,
    RunJobResponse,
    RunResponse,
    RunStepResponse,
)
from ai_ops.domain.runs import AgentDecision, IncidentSnapshot, RunState, RunStatus
from ai_ops.models.base import ModelProviderError
from ai_ops.models.providers import ModelProviders
from ai_ops.persistence.models import ActionExecution, AgentRun, RunJob
from ai_ops.persistence.repositories.jobs import JobQueue
from ai_ops.persistence.repositories.model_calls import ModelCallRepository
from ai_ops.persistence.repositories.runs import RunRepository
from ai_ops.telemetry import span
from ai_ops.tools.dispatch import ActionConflictError, ActionRetryableError

router = APIRouter(tags=["runs"])


def get_model_providers(request: Request) -> ModelProviders:
    return cast(ModelProviders, request.app.state.model_providers)


Providers = Annotated[ModelProviders, Depends(get_model_providers)]


def present_run(run: AgentRun) -> RunResponse:
    return RunResponse(
        id=run.id,
        incident_id=run.incident_id,
        incident_snapshot=IncidentSnapshot.model_validate(run.incident_snapshot_json),
        current_state=RunState(run.current_state),
        status=RunStatus(run.status),
        sequence_number=run.sequence_number,
        max_steps=run.max_steps,
        model_provider=run.model_provider,
        model_routing="adaptive" if run.routing_json is not None else "fixed",
        model_name=run.model_name,
        reasoning_effort=run.reasoning_effort,
        pending_decision=AgentDecision.model_validate(run.pending_decision_json)
        if run.pending_decision_json is not None
        else None,
        summary=run.summary,
        created_at=run.created_at,
        updated_at=run.updated_at,
        finished_at=run.finished_at,
    )


@router.post(
    "/incidents/{incident_id}/runs", response_model=RunResponse, status_code=201
)
async def create_run(
    incident_id: UUID,
    data: RunCreate,
    session: Session,
    executor: Executor,
    response: Response,
    providers: Providers,
) -> RunResponse:
    try:
        with span("run.create") as operation:
            run = await AgentEngine(session, executor, providers).create(
                incident_id,
                data.max_steps,
                data.model_provider,
                background=data.background,
                routing=data.model_routing,
            )
            operation.set_attribute("run.id", str(run.id))
            operation.set_attribute("incident.id", str(incident_id))
    except ModelProviderError as error:
        raise HTTPException(status_code=503, detail=error.message) from error
    except RunNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    response.headers["Location"] = f"/runs/{run.id}"
    return present_run(run)


@router.post("/runs/{run_id}/step", response_model=RunResponse)
async def advance_run(
    run_id: UUID,
    data: RunAdvance,
    session: Session,
    executor: Executor,
    providers: Providers,
    action_sessions: ActionSessions,
) -> RunResponse:
    try:
        run = await AgentEngine(
            session, executor, providers, action_sessions=action_sessions
        ).step(run_id, data.expected_sequence_number)
    except ActionRetryableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ModelProviderError as error:
        raise HTTPException(status_code=503, detail=error.message) from error
    except RunNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (RunConflictError, ActionConflictError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return present_run(run)


@router.get("/runs/{run_id}", response_model=RunResponse)
async def get_run(run_id: UUID, session: Session) -> RunResponse:
    run = await RunRepository(session).get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return present_run(run)


@router.get("/runs/{run_id}/steps", response_model=list[RunStepResponse])
async def get_run_steps(run_id: UUID, session: Session) -> list[RunStepResponse]:
    repository = RunRepository(session)
    if await repository.get(run_id) is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return [
        RunStepResponse.model_validate(step) for step in await repository.steps(run_id)
    ]


@router.get("/runs/{run_id}/action-executions")
async def get_action_executions(
    run_id: UUID, session: Session
) -> list[ActionExecutionResponse]:
    if await RunRepository(session).get(run_id) is None:
        raise HTTPException(status_code=404, detail="Run not found")
    rows = await session.scalars(
        select(ActionExecution)
        .where(ActionExecution.run_id == run_id)
        .order_by(ActionExecution.step_number)
    )
    return [ActionExecutionResponse.model_validate(row) for row in rows]


@router.get("/runs/{run_id}/model-calls", response_model=list[ModelCallResponse])
async def get_model_calls(run_id: UUID, session: Session) -> list[ModelCallResponse]:
    if await RunRepository(session).get(run_id) is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return [
        ModelCallResponse.model_validate(call)
        for call in await ModelCallRepository(session).list(run_id)
    ]


@router.get("/runs/{run_id}/job")
async def get_run_job(run_id: UUID, session: Session) -> RunJobResponse:
    job = await session.get(RunJob, run_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Run has no background job")
    return RunJobResponse.model_validate(job)


@router.post("/runs/{run_id}/job/retry")
async def retry_run_job(run_id: UUID, session: Session) -> RunJobResponse:
    async with session.begin():
        run = await RunRepository(session).get(run_id, lock=True)
        job = await session.get(RunJob, run_id, with_for_update=True)
        if run is None or job is None:
            raise HTTPException(status_code=404, detail="Run has no background job")
        if job.status != "DEAD" or run.status != "ACTIVE":
            raise HTTPException(status_code=409, detail="Job is not eligible for retry")
        job.status = "READY"
        job.available_at = await JobQueue(session).now()
        job.failures = 0
        job.last_error = None
    return RunJobResponse.model_validate(job)
