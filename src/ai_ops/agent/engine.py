from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.agent.transitions import TERMINAL_STATES, status_for, validate_transition
from ai_ops.config import Settings
from ai_ops.domain.runs import AgentDecision, IncidentSnapshot, RunState
from ai_ops.models.providers import ModelProviders
from ai_ops.models.service import build_request, generate_decision
from ai_ops.persistence.models import AgentRun, Incident, RunStep
from ai_ops.persistence.repositories.model_calls import ModelCallRepository
from ai_ops.persistence.repositories.runs import RunRepository
from ai_ops.persistence.repositories.tool_executions import ToolExecutionRepository
from ai_ops.tools.executor import ToolExecutor


class RunNotFoundError(LookupError):
    pass


class RunConflictError(ValueError):
    pass


class AgentEngine:
    def __init__(
        self,
        session: AsyncSession,
        executor: ToolExecutor,
        providers: ModelProviders | None = None,
    ) -> None:
        self.session = session
        self.executor = executor
        self.runs = RunRepository(session)
        self.providers = providers or ModelProviders(Settings())

    async def create(
        self, incident_id: UUID, max_steps: int, provider_name: str | None = None
    ) -> AgentRun:
        selected = provider_name or self.providers.settings.model_provider
        self.providers.get(selected)
        async with self.session.begin():
            incident = await self.session.get(Incident, incident_id)
            if incident is None:
                raise RunNotFoundError("Incident not found")
            snapshot = IncidentSnapshot(
                title=incident.title,
                service=incident.service,
                severity=incident.severity,
                description=incident.description,
                started_at=incident.started_at,
            )
            run = AgentRun(
                incident_id=incident.id,
                incident_snapshot_json=snapshot.model_dump(mode="json"),
                current_state=RunState.NEW,
                status=status_for(RunState.NEW),
                sequence_number=0,
                max_steps=max_steps,
                model_provider=selected,
                model_name=self.providers.settings.model_name
                if selected == "openai"
                else "deterministic-v1",
                reasoning_effort=self.providers.settings.model_reasoning_effort
                if selected == "openai"
                else "none",
            )
            self.session.add(run)
            await self.session.flush()
            self.session.add(
                RunStep(
                    run_id=run.id,
                    sequence_number=0,
                    state_before=None,
                    state_after=RunState.NEW,
                    step_type="CREATED",
                    reason="Run created from an immutable incident snapshot",
                    payload_json={
                        "provider": selected,
                        "model": run.model_name,
                        "max_steps": max_steps,
                    },
                )
            )
            await self.session.flush()
            await self.session.refresh(run)
        return run

    async def step(self, run_id: UUID, expected_sequence_number: int) -> AgentRun:
        async with self.session.begin():
            run = await self.runs.get(run_id, lock=True)
            if run is None:
                raise RunNotFoundError("Run not found")
            state = RunState(run.current_state)
            if state in TERMINAL_STATES:
                raise RunConflictError("Terminal runs cannot advance")
            if run.sequence_number != expected_sequence_number:
                raise RunConflictError(
                    "Run has advanced; retrieve its current sequence number"
                )
            if run.sequence_number + 1 >= run.max_steps:
                await self._transition(
                    run,
                    RunState.ESCALATED,
                    "Step budget exhausted",
                    "BUDGET_EXCEEDED",
                    {},
                )
            else:
                await self._advance(run, state)
            await self.session.flush()
            await self.session.refresh(run)
        return run

    async def _advance(self, run: AgentRun, state: RunState) -> None:
        if state == RunState.NEW:
            await self._transition(
                run, RunState.TRIAGE, "Begin incident triage", "TRANSITION", {}
            )
        elif state == RunState.TRIAGE:
            await self._transition(
                run,
                RunState.GATHER_CONTEXT,
                "Use the stored incident snapshot",
                "TRANSITION",
                {},
            )
        elif state == RunState.GATHER_CONTEXT:
            await self._transition(
                run,
                RunState.PLAN,
                "Reconstruct evidence from committed run steps",
                "TRANSITION",
                {},
            )
        elif state == RunState.PLAN:
            context = await self.runs.context(run)
            request = build_request(
                context,
                self.executor.registry,
                run.model_name,
                run.reasoning_effort,
                run.max_steps - run.sequence_number,
                self.providers.settings.model_max_output_tokens,
            )
            call = await generate_decision(
                self.providers.get(run.model_provider),
                run.model_provider,
                request,
                self.executor.registry,
                self.providers.settings.model_timeout_seconds,
            )
            payload: dict[str, object] = {"model_call_id": str(call.id)}
            if call.error is not None or call.decision is None:
                error_code = call.error.code if call.error else "INVALID_DECISION"
                if call.error:
                    payload["error"] = call.error.model_dump(mode="json")
                step = await self._transition(
                    run,
                    RunState.FAILED,
                    f"Model decision failed: {error_code}",
                    "DECISION_FAILED",
                    payload,
                )
                await ModelCallRepository(self.session).record(call, run.id, step.id)
                return
            decision = call.decision
            payload["decision"] = decision.model_dump(mode="json")
            if decision.decision_type == "ESCALATE":
                step = await self._transition(
                    run,
                    RunState.ESCALATED,
                    decision.reason,
                    "ESCALATED",
                    payload,
                )
            else:
                run.pending_decision_json = decision.model_dump(mode="json")
                step = await self._transition(
                    run,
                    RunState.ACTION_SELECTED,
                    decision.reason,
                    "ACTION_SELECTED",
                    payload,
                )
            await ModelCallRepository(self.session).record(call, run.id, step.id)
        elif state == RunState.ACTION_SELECTED:
            await self._transition(
                run,
                RunState.EXECUTING,
                "Prepare the stored read-only tool request",
                "TRANSITION",
                {},
            )
        elif state == RunState.EXECUTING:
            decision = AgentDecision.model_validate(run.pending_decision_json)
            if decision.tool_name is None or decision.tool_arguments is None:
                await self._transition(
                    run,
                    RunState.FAILED,
                    "Pending action is missing tool details",
                    "ACTION_FAILED",
                    {},
                )
                return
            result = await self.executor.execute(
                decision.tool_name, decision.tool_arguments
            )
            step = await self._transition(
                run,
                RunState.VERIFY,
                "Inspect the completed tool result",
                "TOOL_EXECUTED",
                {"tool_result": result.model_dump(mode="json")},
            )
            await ToolExecutionRepository(self.session).record(
                decision.tool_arguments, result, run_id=run.id, step_id=step.id
            )
            run.pending_decision_json = None
        elif state == RunState.VERIFY:
            context = await self.runs.context(run)
            if not context.evidence:
                await self._transition(
                    run,
                    RunState.FAILED,
                    "Verification has no persisted evidence",
                    "VERIFICATION_FAILED",
                    {},
                )
                return
            latest = context.evidence[-1]
            if latest.status == "FAILED":
                code = latest.error.code if latest.error else "UNKNOWN"
                await self._transition(
                    run,
                    RunState.FAILED,
                    f"Tool investigation failed: {code}",
                    "VERIFICATION_FAILED",
                    {},
                )
            elif (
                latest.tool_name == "get_service_health"
                and latest.output
                and latest.output.get("status") == "healthy"
            ):
                await self._transition(
                    run,
                    RunState.RESOLVED,
                    "Simulator health is healthy; no remediation is required",
                    "VERIFIED",
                    {},
                )
            else:
                await self._transition(
                    run,
                    RunState.GATHER_CONTEXT,
                    "Evidence saved; continue read-only investigation",
                    "VERIFIED",
                    {},
                )

    async def _transition(
        self,
        run: AgentRun,
        after: RunState,
        reason: str,
        step_type: str,
        payload: dict[str, object],
    ) -> RunStep:
        before = RunState(run.current_state)
        validate_transition(before, after)
        run.sequence_number += 1
        run.current_state = after
        run.status = status_for(after)
        if after in TERMINAL_STATES:
            run.summary = reason
            run.finished_at = datetime.now(UTC)
            run.pending_decision_json = None
        step = RunStep(
            run_id=run.id,
            sequence_number=run.sequence_number,
            state_before=before,
            state_after=after,
            step_type=step_type,
            reason=reason,
            payload_json=payload,
        )
        self.session.add(step)
        await self.session.flush()
        return step
