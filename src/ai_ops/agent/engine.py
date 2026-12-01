from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ai_ops.agent.budgets import exhausted, model_limit, repeated, stored_budget
from ai_ops.agent.routing import (
    TRANSIENT,
    ConfiguredProvider,
    Route,
    choose_routes,
    estimate,
)
from ai_ops.agent.transitions import TERMINAL_STATES, status_for, validate_transition
from ai_ops.config import Settings
from ai_ops.domain.approvals import ApprovalGrant, ApprovalStatus, action_hash
from ai_ops.domain.incidents import IncidentStatus
from ai_ops.domain.model_routing import ModelRates, RoutingMode
from ai_ops.domain.policy import PolicyOutcome
from ai_ops.domain.runs import AgentContext, AgentDecision, IncidentSnapshot, RunState
from ai_ops.models.base import ModelCallResult
from ai_ops.models.providers import ModelProviders
from ai_ops.models.service import build_request, generate_decision
from ai_ops.persistence.models import (
    AgentRun,
    ApprovalRequest,
    Incident,
    RunJob,
    RunStep,
)
from ai_ops.persistence.repositories.approvals import ApprovalRepository
from ai_ops.persistence.repositories.jobs import JobQueue
from ai_ops.persistence.repositories.model_calls import ModelCallRepository
from ai_ops.persistence.repositories.runs import RunRepository
from ai_ops.persistence.repositories.tool_executions import ToolExecutionRepository
from ai_ops.simulator.catalog import Scenario
from ai_ops.telemetry import current_traceparent, event, span
from ai_ops.tools.base import ToolErrorCode, ToolExecutionError, ToolResult
from ai_ops.tools.dispatch import ActionDispatcher
from ai_ops.tools.executor import ToolExecutor


class RunNotFoundError(LookupError):
    pass


class RunConflictError(ValueError):
    pass


def approval_grant(request: ApprovalRequest) -> ApprovalGrant:
    return ApprovalGrant(
        run_id=request.run_id,
        requested_at=request.requested_at,
        expires_at=request.expires_at,
        environment_version=request.environment_version,
        action_hash=request.action_hash,
    )


class AgentEngine:
    def __init__(
        self,
        session: AsyncSession,
        executor: ToolExecutor,
        providers: ModelProviders | None = None,
        *,
        action_sessions: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self.session = session
        self.executor = executor
        self.runs = RunRepository(session)
        self.jobs = JobQueue(session)
        self.approvals = ApprovalRepository(session)
        self.providers = providers or ModelProviders(Settings())
        self.dispatcher = (
            ActionDispatcher(action_sessions, executor)
            if action_sessions is not None
            else None
        )

    async def create(
        self,
        incident_id: UUID,
        max_steps: int,
        provider_name: str | None = None,
        *,
        background: bool = False,
        routing: RoutingMode = "fixed",
    ) -> AgentRun:
        selected = provider_name or self.providers.settings.model_provider
        self.providers.get(selected)
        settings = self.providers.settings
        model_name = {
            "openai": settings.model_name,
            "ollama": settings.ollama_model,
            "vllm": settings.vllm_model,
        }.get(selected, "deterministic-v1")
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
                budget_json=settings.run_budget.model_dump(mode="json"),
                simulator_scenario=settings.simulator_scenario,
                routing_json=settings.model_routing.model_dump(mode="json")
                if routing == "adaptive"
                else None,
                model_provider=selected,
                model_name=model_name,
                reasoning_effort=settings.model_reasoning_effort
                if selected == "openai"
                else "none",
            )
            self.session.add(run)
            await self.session.flush()
            if background:
                self.session.add(
                    RunJob(run_id=run.id, traceparent=current_traceparent())
                )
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
                        "routing": routing,
                        "model": run.model_name,
                        "max_steps": max_steps,
                        "limits": settings.run_budget.model_dump(mode="json"),
                        "simulator_scenario": settings.simulator_scenario,
                    },
                )
            )
            await self.session.flush()
            await self.session.refresh(run)
        event(
            "run.created",
            run_id=str(run.id),
            incident_id=str(incident_id),
            model_name=run.model_name,
        )
        return run

    async def step(
        self,
        run_id: UUID,
        expected_sequence_number: int,
        *,
        lease_token: UUID | None = None,
    ) -> AgentRun:
        with span("run.step") as operation:
            operation.set_attribute("run.id", str(run_id))
            return await self._step(run_id, expected_sequence_number, lease_token)

    async def _step(
        self, run_id: UUID, expected_sequence_number: int, lease_token: UUID | None
    ) -> AgentRun:
        async with self.session.begin():
            run = await self.runs.get(run_id, lock=True)
            if run is None:
                raise RunNotFoundError("Run not found")
            job = await self.session.get(RunJob, run_id)
            if job is not None and lease_token is None:
                raise RunConflictError("This run is managed by the background worker")
            if lease_token is not None and not await self.jobs.valid(
                run_id, lease_token
            ):
                raise RunConflictError("Worker no longer owns the run lease")
            state = RunState(run.current_state)
            if state in TERMINAL_STATES:
                raise RunConflictError("Terminal runs cannot advance")
            if run.sequence_number != expected_sequence_number:
                raise RunConflictError(
                    "Run has advanced; retrieve its current sequence number"
                )
            scenario = run.simulator_scenario or Scenario.BAD_DEPLOYMENT
            if scenario != self.providers.settings.simulator_scenario:
                raise RunConflictError("Run belongs to a different simulator scenario")
            approval = None
            if state in {
                RunState.AWAITING_APPROVAL,
                RunState.ACTION_SELECTED,
                RunState.EXECUTING,
            }:
                approval = await self.approvals.open_for_run(run.id)
            limit = await exhausted(self.session, run, state)
            now = datetime.now(UTC)
            if (
                state != RunState.EXECUTING
                and approval is not None
                and now >= approval.expires_at
                and approval.expires_at < stored_budget(run).deadline(run.created_at)
            ):
                approval.status = ApprovalStatus.EXPIRED
                await self._transition(
                    run,
                    RunState.ESCALATED,
                    "Approval expired",
                    "APPROVAL_EXPIRED",
                    {"approval_id": str(approval.id)},
                )
            elif limit or run.sequence_number + 1 >= run.max_steps:
                if approval is not None:
                    approval.status = ApprovalStatus.INVALIDATED
                await self._transition(
                    run,
                    RunState.ESCALATED,
                    limit or "Step budget exhausted",
                    "BUDGET_EXCEEDED",
                    {"approval_id": str(approval.id)} if approval else {},
                )
            elif state == RunState.AWAITING_APPROVAL:
                raise RunConflictError("Run is awaiting a human approval decision")
            elif state == RunState.EXECUTING:
                await self._execute_action(run, approval)
            else:
                await self._advance(run, state)
            await self.session.flush()
            await self.session.refresh(run)
        return run

    async def decide_approval(
        self,
        approval_id: UUID,
        decision: Literal[ApprovalStatus.APPROVED, ApprovalStatus.DENIED],
        *,
        actor_role: str = "local",
    ) -> ApprovalRequest:
        async with self.session.begin():
            run_id = await self.approvals.run_id(approval_id)
            if run_id is None:
                raise RunNotFoundError("Approval request not found")
            run = await self.runs.get(run_id, lock=True)
            approval = await self.approvals.get(approval_id)
            if (
                run is None
                or approval is None
                or run.current_state != RunState.AWAITING_APPROVAL
                or approval.status != ApprovalStatus.PENDING
            ):
                raise RunConflictError("Approval request can no longer be decided")
            if (
                run.simulator_scenario or Scenario.BAD_DEPLOYMENT
            ) != self.providers.settings.simulator_scenario:
                raise RunConflictError("Run belongs to a different simulator scenario")
            now = datetime.now(UTC)
            if now >= approval.expires_at:
                raise RunConflictError("Approval has expired")
            if decision == ApprovalStatus.APPROVED:
                grant = approval_grant(approval)
                if not grant.matches(
                    run.id, approval.tool_name, approval.arguments_json
                ):
                    raise RunConflictError(
                        "Approval request no longer matches its hash"
                    )
                try:
                    proposed = AgentDecision.model_validate(run.pending_decision_json)
                except ValidationError as error:
                    raise RunConflictError("Pending action is invalid") from error
                if (
                    proposed.tool_name is None
                    or proposed.tool_arguments is None
                    or not grant.matches(
                        run.id, proposed.tool_name, proposed.tool_arguments
                    )
                ):
                    raise RunConflictError(
                        "Pending action differs from approval request"
                    )
            approval.status = decision
            approval.decided_at = now
            approved = decision == ApprovalStatus.APPROVED
            await self._transition(
                run,
                RunState.ACTION_SELECTED if approved else RunState.ESCALATED,
                "Operator approved the action"
                if approved
                else "Operator denied the action",
                "APPROVAL_GRANTED" if approved else "APPROVAL_DENIED",
                {
                    "approval_id": str(approval.id),
                    "action_hash": approval.action_hash,
                    "actor_role": actor_role,
                },
            )
            await self.jobs.approval_decided(run.id, approved)
        event("approval.decided", run_id=str(run_id), status=decision)
        return approval

    async def _request_approval(
        self, run: AgentRun, decision: AgentDecision, payload: dict[str, object]
    ) -> RunStep:
        required_steps = 5 if decision.tool_name == "rollback_deployment" else 4
        if run.sequence_number + required_steps >= run.max_steps:
            return await self._transition(
                run,
                RunState.ESCALATED,
                "Step budget cannot accommodate the approved action workflow",
                "BUDGET_EXCEEDED",
                payload,
            )
        assert decision.tool_name is not None and decision.tool_arguments is not None
        try:
            version = await self.executor.approval_version(
                decision.tool_name, decision.tool_arguments, self.session
            )
        except ToolExecutionError as error:
            return await self._transition(
                run,
                RunState.ESCALATED,
                f"Proposed action is unavailable: {error.code}",
                "APPROVAL_UNAVAILABLE",
                payload,
            )
        now = datetime.now(UTC)
        expires_at = min(
            now + timedelta(minutes=15), stored_budget(run).deadline(run.created_at)
        )
        if expires_at <= now:
            return await self._transition(
                run,
                RunState.ESCALATED,
                "Elapsed time budget exhausted",
                "BUDGET_EXCEEDED",
                payload,
            )
        approval_id = uuid4()
        digest = action_hash(
            run.id,
            decision.tool_name,
            decision.tool_arguments,
            now,
            expires_at,
            version,
        )
        run.pending_decision_json = decision.model_dump(mode="json")
        step = await self._transition(
            run,
            RunState.AWAITING_APPROVAL,
            f"Tool requires human approval: {decision.tool_name}",
            "APPROVAL_REQUIRED",
            {**payload, "approval_id": str(approval_id), "action_hash": digest},
        )
        self.session.add(
            ApprovalRequest(
                id=approval_id,
                run_id=run.id,
                request_step_id=step.id,
                tool_name=decision.tool_name,
                arguments_json=decision.tool_arguments,
                action_hash=digest,
                environment_version=version,
                status=ApprovalStatus.PENDING,
                requested_at=now,
                expires_at=expires_at,
            )
        )
        with span("approval.request") as operation:
            operation.set_attribute("tool.name", decision.tool_name)
            operation.set_attribute("approval.id", str(approval_id))
            event(
                "approval.requested",
                run_id=str(run.id),
                incident_id=str(run.incident_id),
                step_id=str(step.id),
                tool_name=decision.tool_name,
            )
        return step

    async def _execute_action(
        self, run: AgentRun, approval: ApprovalRequest | None
    ) -> None:
        try:
            decision = AgentDecision.model_validate(run.pending_decision_json)
        except ValidationError:
            decision = None
        if (
            decision is None
            or decision.tool_name is None
            or decision.tool_arguments is None
            or (approval is not None and approval.status != ApprovalStatus.APPROVED)
        ):
            if approval is not None:
                approval.status = ApprovalStatus.INVALIDATED
            await self._transition(
                run,
                RunState.FAILED,
                "Pending action or approval is invalid",
                "ACTION_FAILED",
                {"approval_id": str(approval.id)} if approval else {},
            )
            return
        assert self.dispatcher is not None
        result = await self.dispatcher.dispatch(
            run.id,
            run.sequence_number + 1,
            decision.tool_name,
            decision.tool_arguments,
            incident_service=IncidentSnapshot.model_validate(
                run.incident_snapshot_json
            ).service,
            approval=approval_grant(approval) if approval else None,
        )
        payload: dict[str, object] = {"tool_result": result.model_dump(mode="json")}
        code = result.error.code if result.error else None
        blocked = {
            ToolErrorCode.APPROVAL_EXPIRED,
            ToolErrorCode.APPROVAL_MISMATCH,
            ToolErrorCode.APPROVAL_STALE,
            ToolErrorCode.PERMISSION_DENIED,
            ToolErrorCode.INVALID_ARGUMENTS,
            ToolErrorCode.UNKNOWN_TOOL,
        }
        if approval is not None:
            payload["approval_id"] = str(approval.id)
            if code == ToolErrorCode.APPROVAL_EXPIRED:
                approval.status = ApprovalStatus.EXPIRED
            elif code in blocked:
                approval.status = ApprovalStatus.INVALIDATED
            else:
                approval.status = ApprovalStatus.CONSUMED
                approval.consumed_at = datetime.now(UTC)
        if code == ToolErrorCode.EXECUTION_IN_DOUBT:
            step = await self._transition(
                run,
                RunState.ESCALATED,
                "Execution outcome is uncertain and needs operator review",
                "EXECUTION_IN_DOUBT",
                payload,
            )
        elif approval is not None and code in blocked:
            step = await self._transition(
                run,
                RunState.ESCALATED,
                "Approval expired"
                if code == ToolErrorCode.APPROVAL_EXPIRED
                else f"Approved action blocked: {code}",
                "APPROVAL_BLOCKED",
                payload,
            )
        else:
            step = await self._transition(
                run,
                RunState.VERIFY,
                "Inspect the completed tool result",
                "TOOL_EXECUTED",
                payload,
            )
        await ToolExecutionRepository(self.session).record(
            decision.tool_arguments, result, run_id=run.id, step_id=step.id
        )
        run.pending_decision_json = None

    async def _verify_rollback(self, run: AgentRun, rollback: ToolResult) -> None:
        snapshot = IncidentSnapshot.model_validate(run.incident_snapshot_json)
        arguments: dict[str, object] = {"service_name": snapshot.service}
        assert self.dispatcher is not None
        health = await self.dispatcher.dispatch(
            run.id,
            run.sequence_number + 1,
            "get_service_health",
            arguments,
            incident_service=snapshot.service,
        )
        payload: dict[str, object] = {
            "rollback_execution_id": str(rollback.execution_id),
            "tool_result": health.model_dump(mode="json"),
        }
        if health.status == "FAILED":
            code = health.error.code if health.error else "UNKNOWN"
            state = RunState.FAILED
            reason = f"Post-rollback health check failed: {code}"
        elif health.output is None or health.output.get("status") != "healthy":
            state = RunState.ESCALATED
            reason = "Service remains unhealthy after rollback"
        else:
            incident = await self.session.scalar(
                select(Incident).where(Incident.id == run.incident_id).with_for_update()
            )
            if (
                incident is None
                or incident.service != snapshot.service
                or incident.started_at != snapshot.started_at
            ):
                state = RunState.ESCALATED
                reason = "Service recovered, but incident scope changed during the run"
            else:
                incident.status = IncidentStatus.RESOLVED
                state = RunState.RESOLVED
                reason = "Service health recovered after the approved rollback"
        step = await self._transition(run, state, reason, "RECOVERY_CHECKED", payload)
        await ToolExecutionRepository(self.session).record(
            arguments, health, run_id=run.id, step_id=step.id
        )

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
            primary, fallback = choose_routes(run, context)
            calls = [await self._invoke_model(run, context, primary)]
            first = calls[0]
            limit = None
            if (
                fallback is not None
                and first.error is not None
                and first.error.code in TRANSIENT
            ):
                limit = (
                    "Elapsed time budget exhausted"
                    if datetime.now(UTC) >= stored_budget(run).deadline(run.created_at)
                    else await model_limit(self.session, run, first)
                )
                if limit is None:
                    calls.append(
                        await self._invoke_model(run, context, fallback, attempt=2)
                    )
            call = calls[-1]
            payload: dict[str, object] = {"model_call_id": str(call.id)}
            if len(calls) > 1:
                payload["model_attempt_ids"] = [str(item.id) for item in calls]
            if call.policy_decision is not None:
                payload["policy_decision"] = call.policy_decision.model_dump(
                    mode="json"
                )
            if call.error is not None or call.decision is None:
                error_code = call.error.code if call.error else "INVALID_DECISION"
                if call.error:
                    payload["error"] = call.error.model_dump(mode="json")
                step = await self._transition(
                    run,
                    RunState.ESCALATED if limit else RunState.FAILED,
                    limit or f"Model decision failed: {error_code}",
                    "BUDGET_EXCEEDED" if limit else "DECISION_FAILED",
                    payload,
                )
                with span("persistence.model_call"):
                    for item in calls:
                        await ModelCallRepository(self.session).record(
                            item, run.id, step.id
                        )
                return
            decision = call.decision
            payload["decision"] = decision.model_dump(mode="json")
            if await repeated(self.session, run, self.executor.registry, decision):
                step = await self._transition(
                    run,
                    RunState.ESCALATED,
                    "Repeated action limit exhausted",
                    "REPEATED_ACTION",
                    payload,
                )
            elif (
                call.policy_decision is not None
                and call.policy_decision.outcome == PolicyOutcome.REQUIRE_APPROVAL
            ):
                step = await self._request_approval(run, decision, payload)
            elif decision.decision_type == "ESCALATE":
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
            with span("persistence.model_call"):
                for item in calls:
                    await ModelCallRepository(self.session).record(
                        item, run.id, step.id
                    )
        elif state == RunState.ACTION_SELECTED:
            await self._transition(
                run,
                RunState.EXECUTING,
                "Prepare the stored tool request",
                "TRANSITION",
                {},
            )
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
            elif latest.tool_name == "rollback_deployment":
                limit = await exhausted(self.session, run, state, verify_tool=True)
                if limit is None:
                    await self._verify_rollback(run, latest)
                else:
                    await self._transition(
                        run, RunState.ESCALATED, limit, "BUDGET_EXCEEDED", {}
                    )
            else:
                await self._transition(
                    run,
                    RunState.GATHER_CONTEXT,
                    "Evidence saved; continue investigation",
                    "VERIFIED",
                    {},
                )

    async def _invoke_model(
        self, run: AgentRun, context: AgentContext, route: Route, *, attempt: int = 1
    ) -> ModelCallResult:
        target = route.target
        settings = self.providers.settings
        request = build_request(
            context,
            self.executor.registry,
            target.model_name,
            target.reasoning_effort,
            run.max_steps - run.sequence_number,
            settings.model_max_output_tokens,
            policy=self.executor.policy,
        )
        with span("model.call") as operation:
            operation.set_attribute("model.name", target.model_name)
            operation.set_attribute("model.provider", target.provider)
            operation.set_attribute("model.route", route.name)
            call = await generate_decision(
                ConfiguredProvider(self.providers, target.provider),
                target.provider,
                request,
                self.executor.registry,
                settings.model_timeout_seconds,
                policy=self.executor.policy,
            )
            if call.error:
                operation.set_attribute("error.code", call.error.code)
            event(
                "model.completed",
                run_id=str(run.id),
                incident_id=str(run.incident_id),
                model_name=target.model_name,
                error_code=call.error.code if call.error else None,
                status="FAILED" if call.error else "SUCCEEDED",
            )
        rates = target.rates
        budget = stored_budget(run)
        if route.name == "fixed" and budget.max_estimated_cost_usd is not None:
            rates = ModelRates(
                input_per_million=budget.input_cost_per_million,
                output_per_million=budget.output_cost_per_million,
            )
        return call.model_copy(
            update={
                "route": route.name,
                "attempt": attempt,
                "estimated_cost_usd": estimate(
                    rates, call.usage.input_tokens, call.usage.output_tokens
                ),
            }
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
        with span("persistence.step") as operation:
            operation.set_attribute("run.state", after)
            self.session.add(step)
            await self.session.flush()
            operation.set_attribute("step.id", str(step.id))
        event(
            "run.transition",
            run_id=str(run.id),
            incident_id=str(run.incident_id),
            step_id=str(step.id),
            status=after,
        )
        return step
