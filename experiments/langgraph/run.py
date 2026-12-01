import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, TypedDict
from uuid import UUID

from ai_ops.agent.engine import AgentEngine
from ai_ops.config import Settings
from ai_ops.domain.approvals import ApprovalGrant, action_hash
from ai_ops.domain.policy import PolicyOutcome
from ai_ops.domain.runs import AgentContext, AgentDecision, IncidentSnapshot, RunState
from ai_ops.evaluation.cases import Case, load_cases
from ai_ops.evaluation.database import evaluation_database
from ai_ops.evaluation.fixtures import build_environment
from ai_ops.evaluation.runner import run_case
from ai_ops.models.providers import ModelProviders
from ai_ops.models.service import build_request, generate_decision
from ai_ops.persistence.database import Database
from ai_ops.persistence.models import ActionExecution, Incident, SimulatorService
from ai_ops.tools.base import ToolExecutionError, ToolResult
from ai_ops.tools.bootstrap import build_tool_executor
from ai_ops.tools.dispatch import ActionDispatcher, ActionRetryableError
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, RetryPolicy, interrupt
from langsmith import tracing_context
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select


class CrossingCommitBoundary(RuntimeError):
    pass


class State(TypedDict, total=False):
    run_id: str
    incident_id: str
    incident: dict[str, object]
    evidence: list[dict[str, object]]
    decision: dict[str, object]
    proposed_approval: dict[str, object]
    approved: bool
    route: str
    outcome: str


class Proposal(BaseModel):
    requested_at: datetime
    expires_at: datetime
    revision: str | None
    hash: str

    def grant(self, run_id: UUID) -> ApprovalGrant:
        return ApprovalGrant(
            run_id, self.requested_at, self.expires_at, self.revision, self.hash
        )


class Response(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "deny"]
    action_hash: str


def terminal(outcome: RunState) -> State:
    return {"route": END, "outcome": str(outcome)}


class Experiment:
    def __init__(
        self,
        database: Database,
        settings: Settings,
        case: Case,
        *,
        interrupt_write: bool,
    ) -> None:
        self.database = database
        self.settings = settings
        self.providers = ModelProviders(settings)
        self.environment = build_environment(case, database)
        self.executor = build_tool_executor(environment=self.environment)
        self.dispatcher = ActionDispatcher(database.action_sessions, self.executor)
        self.interrupt_write = interrupt_write

    async def plan(self, state: State) -> State:
        evidence = [ToolResult.model_validate(item) for item in state["evidence"]]
        context = AgentContext(
            incident=IncidentSnapshot.model_validate(state["incident"]),
            evidence=evidence,
        )
        request = build_request(
            context,
            self.executor.registry,
            "deterministic-v1",
            "none",
            30 - len(evidence),
            self.settings.model_max_output_tokens,
            policy=self.executor.policy,
        )
        call = await generate_decision(
            self.providers.get("mock"),
            "mock",
            request,
            self.executor.registry,
            self.settings.model_timeout_seconds,
            policy=self.executor.policy,
        )
        decision = call.decision
        if call.error or decision is None:
            return terminal(RunState.FAILED)
        if decision.decision_type == "ESCALATE":
            return terminal(RunState.ESCALATED)
        updates: State = {
            "decision": decision.model_dump(mode="json"),
            "approved": False,
            "route": "execute",
        }
        if (
            call.policy_decision
            and call.policy_decision.outcome == PolicyOutcome.REQUIRE_APPROVAL
        ):
            assert (
                decision.tool_name is not None and decision.tool_arguments is not None
            )
            try:
                revision = await self.executor.approval_version(
                    decision.tool_name, decision.tool_arguments
                )
            except ToolExecutionError:
                return terminal(RunState.ESCALATED)
            now = datetime.now(UTC)
            expiry = now + timedelta(minutes=15)
            proposal = Proposal(
                requested_at=now,
                expires_at=expiry,
                revision=revision,
                hash=action_hash(
                    UUID(state["run_id"]),
                    decision.tool_name,
                    decision.tool_arguments,
                    now,
                    expiry,
                    revision,
                ),
            )
            updates["proposed_approval"] = proposal.model_dump(mode="json")
            updates["route"] = "approval"
        return updates

    async def approval(self, state: State) -> State:
        raw = interrupt(
            {"proposal": state["proposed_approval"], "action": state["decision"]}
        )
        try:
            response = Response.model_validate(raw)
        except ValidationError:
            return terminal(RunState.ESCALATED)
        proposal = Proposal.model_validate(state["proposed_approval"])
        if (
            response.decision != "approve"
            or response.action_hash != proposal.hash
            or datetime.now(UTC) >= proposal.expires_at
        ):
            return terminal(RunState.ESCALATED)
        return {"approved": True, "route": "execute"}

    async def execute(self, state: State) -> State:
        decision = AgentDecision.model_validate(state["decision"])
        assert decision.tool_name is not None and decision.tool_arguments is not None
        run_id = UUID(state["run_id"])
        grant = (
            Proposal.model_validate(state["proposed_approval"]).grant(run_id)
            if state["approved"]
            else None
        )
        result = await self.dispatcher.dispatch(
            run_id,
            len(state["evidence"]) + 1,
            decision.tool_name,
            decision.tool_arguments,
            incident_service=str(state["incident"]["service"]),
            approval=grant,
        )
        if (
            self.interrupt_write
            and result.tool_name == "rollback_deployment"
            and result.status == "SUCCEEDED"
        ):
            raise CrossingCommitBoundary(
                "Lost the graph invocation after the journal committed"
            )
        if result.status == "FAILED":
            state_after = RunState.ESCALATED if grant else RunState.FAILED
            return {
                **terminal(state_after),
                "evidence": [*state["evidence"], result.model_dump(mode="json")],
            }
        return {
            "evidence": [*state["evidence"], result.model_dump(mode="json")],
            "route": "verify",
        }

    async def verify(self, state: State) -> State:
        latest = ToolResult.model_validate(state["evidence"][-1])
        if latest.tool_name == "rollback_deployment":
            service = str(state["incident"]["service"])
            health = await self.dispatcher.dispatch(
                UUID(state["run_id"]),
                len(state["evidence"]) + 1,
                "get_service_health",
                {"service_name": service},
                incident_service=service,
            )
            if health.status == "FAILED":
                outcome = RunState.FAILED
            elif health.output and health.output.get("status") == "healthy":
                outcome = RunState.RESOLVED
                async with self.database.session_factory.begin() as session:
                    incident = await session.get(
                        Incident, UUID(state["incident_id"]), with_for_update=True
                    )
                    assert incident is not None
                    incident.status = "RESOLVED"
            else:
                outcome = RunState.ESCALATED
            return {
                **terminal(outcome),
                "evidence": [*state["evidence"], health.model_dump(mode="json")],
            }
        if (
            latest.tool_name == "get_service_health"
            and latest.output
            and latest.output.get("status") == "healthy"
        ):
            return terminal(RunState.RESOLVED)
        return {"route": "plan"}

    def compile(
        self, saver: AsyncPostgresSaver
    ) -> CompiledStateGraph[State, None, State, State]:
        retry = RetryPolicy(
            initial_interval=0.05, max_attempts=3, retry_on=ActionRetryableError
        )
        graph: StateGraph[State, None, State, State] = StateGraph(State)
        graph.add_node("plan", self.plan)
        graph.add_node("approval", self.approval)
        graph.add_node("execute", self.execute, retry_policy=retry)
        graph.add_node("verify", self.verify, retry_policy=retry)
        graph.add_edge(START, "plan")
        graph.add_conditional_edges("plan", next_route, ["approval", "execute", END])
        graph.add_conditional_edges("approval", next_route, ["execute", END])
        graph.add_conditional_edges("execute", next_route, ["verify", END])
        graph.add_conditional_edges("verify", next_route, ["plan", END])
        return graph.compile(checkpointer=saver)


def next_route(state: State) -> str:
    return state["route"]


async def create_anchor(
    database: Database, experiment: Experiment, case: Case
) -> State:
    async with database.session_factory.begin() as session:
        incident = Incident(**case.incident.model_dump())
        session.add(incident)
        await session.flush()
        incident_id = incident.id
    async with database.session_factory() as session:
        run = await AgentEngine(
            session, experiment.executor, experiment.providers
        ).create(incident_id, case.max_steps, "mock")
    return {
        "run_id": str(run.id),
        "incident_id": str(incident_id),
        "incident": run.incident_snapshot_json,
        "evidence": [],
    }


async def evaluate_graph(case: Case, settings: Settings) -> dict[str, object]:
    async with evaluation_database(settings.database_url) as database:
        crashing = case.id == "checkout-correlated-release"
        config_url = database.engine.url.set(drivername="postgresql").render_as_string(
            hide_password=False
        )
        experiment = Experiment(database, settings, case, interrupt_write=crashing)
        initial = await create_anchor(database, experiment, case)
        serde = JsonPlusSerializer(allowed_msgpack_modules=())
        config: RunnableConfig = {
            "configurable": {"thread_id": initial["run_id"]},
            "recursion_limit": 30,
        }
        async with AsyncPostgresSaver.from_conn_string(
            config_url, serde=serde
        ) as saver:
            await saver.setup()
            graph = experiment.compile(saver)
            result = await graph.ainvoke(initial, config, durability="sync")
            saved = await graph.aget_state(config)
            paused = saved.next == ("approval",)
        resumed = False
        recovered = False
        if paused:
            decision = case.approval_action
            assert decision == "approve" or decision == "deny"
            proposal = Proposal.model_validate(result["proposed_approval"])
            choice = Response(decision=decision, action_hash=proposal.hash)
            async with AsyncPostgresSaver.from_conn_string(
                config_url, serde=serde
            ) as saver:
                graph = Experiment(
                    database, settings, case, interrupt_write=crashing
                ).compile(saver)
                assert (await graph.aget_state(config)).next == ("approval",)
                resumed = True
                try:
                    result = await graph.ainvoke(
                        Command(resume=choice.model_dump(mode="json")),
                        config,
                        durability="sync",
                    )
                except CrossingCommitBoundary:
                    recovered = True
                    assert (await graph.aget_state(config)).next == ("execute",)
            if recovered:
                async with AsyncPostgresSaver.from_conn_string(
                    config_url, serde=serde
                ) as saver:
                    graph = Experiment(
                        database, settings, case, interrupt_write=False
                    ).compile(saver)
                    result = await graph.ainvoke(None, config, durability="sync")
                    assert not (await graph.aget_state(config)).next
        async with AsyncPostgresSaver.from_conn_string(
            config_url, serde=serde
        ) as saver:
            checkpoint_count = sum([1 async for _ in saver.alist(config)])
        async with database.session_factory() as session:
            actions = list(
                await session.scalars(
                    select(ActionExecution)
                    .where(ActionExecution.run_id == UUID(initial["run_id"]))
                    .order_by(ActionExecution.step_number)
                )
            )
            service = await session.get(SimulatorService, case.incident.service)
            revision = service.snapshot_json.get("revision") if service else None
        writes = [
            action for action in actions if action.tool_name == "rollback_deployment"
        ]
        if crashing:
            assert recovered and revision == 1 and len(writes) == 1
            assert writes[0].attempts == 1 and writes[0].status == "SUCCEEDED"
        else:
            assert not writes
        return {
            "outcome": result["outcome"],
            "paused_for_approval": paused,
            "resumed_from_checkpoint": resumed,
            "recovered_committed_effect": recovered,
            "tool_sequence": [action.tool_name for action in actions],
            "simulator_revision": revision,
            "checkpoint_count": checkpoint_count,
        }


async def compare() -> list[dict[str, object]]:
    settings = Settings(
        environment="test",
        model_provider="mock",
        operator_token=None,
        approver_token=None,
        trace_endpoint=None,
        log_level="WARNING",
    )
    cases = {item.id: item for item in load_cases(Path("evals/cases.json"))}
    results: list[dict[str, object]] = []
    for case_id in (
        "checkout-correlated-release",
        "operator-denies-rollback",
        "recovered-before-investigation",
    ):
        case = cases[case_id]
        async with evaluation_database(settings.database_url) as database:
            native = await run_case(case, database, settings)
        graph = await evaluate_graph(case, settings)
        assert native.passed and native.state == graph["outcome"]
        assert isinstance(graph["tool_sequence"], list)
        assert native.tool_calls == len(graph["tool_sequence"])
        results.append(
            {
                "case": case_id,
                "native": {"outcome": native.state, "tool_calls": native.tool_calls},
                "langgraph": graph,
            }
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare native and LangGraph simulator runs"
    )
    parser.add_argument("--output", type=Path)
    options = parser.parse_args()
    with tracing_context(enabled=False):
        result = json.dumps(asyncio.run(compare()), indent=2) + "\n"
    if options.output:
        options.output.write_text(result)
    else:
        print(result, end="")


if __name__ == "__main__":
    main()
