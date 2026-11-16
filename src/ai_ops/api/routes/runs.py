from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from ai_ops.agent.engine import AgentEngine, RunConflictError, RunNotFoundError
from ai_ops.api.routes.tools import Executor, Session
from ai_ops.api.schemas.runs import (
    ModelCallResponse,
    RunAdvance,
    RunCreate,
    RunResponse,
    RunStepResponse,
)
from ai_ops.domain.runs import AgentDecision, IncidentSnapshot, RunState, RunStatus
from ai_ops.models.base import ModelProviderError
from ai_ops.models.providers import ModelProviders
from ai_ops.persistence.models import AgentRun
from ai_ops.persistence.repositories.model_calls import ModelCallRepository
from ai_ops.persistence.repositories.runs import RunRepository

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
        run = await AgentEngine(session, executor, providers).create(
            incident_id, data.max_steps, data.model_provider
        )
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
) -> RunResponse:
    try:
        run = await AgentEngine(session, executor, providers).step(
            run_id, data.expected_sequence_number
        )
    except ModelProviderError as error:
        raise HTTPException(status_code=503, detail=error.message) from error
    except RunNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except RunConflictError as error:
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


@router.get("/runs/{run_id}/model-calls", response_model=list[ModelCallResponse])
async def get_model_calls(run_id: UUID, session: Session) -> list[ModelCallResponse]:
    if await RunRepository(session).get(run_id) is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return [
        ModelCallResponse.model_validate(call)
        for call in await ModelCallRepository(session).list(run_id)
    ]
