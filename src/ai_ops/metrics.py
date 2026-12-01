from collections.abc import Iterator

from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client.metrics_core import (
    CounterMetricFamily,
    GaugeMetricFamily,
    HistogramMetricFamily,
    Metric,
)
from sqlalchemy import ColumnElement, Float, cast, extract, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.persistence.models import (
    AgentRun,
    ApprovalRequest,
    ModelCall,
    RunStep,
    ToolExecution,
)

BUCKETS = (0.005, 0.025, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300)


class Snapshot:
    def __init__(self) -> None:
        self.metrics: list[Metric] = []

    def collect(self) -> Iterator[Metric]:
        return iter(self.metrics)

    def counter(self, name: str, description: str, value: int) -> None:
        self.metrics.append(CounterMetricFamily(f"ai_ops_{name}", description, value))

    async def duration(
        self,
        session: AsyncSession,
        name: str,
        description: str,
        durations: ColumnElement[float],
    ) -> None:
        counts = [func.count(durations).filter(durations <= limit) for limit in BUCKETS]
        row = (
            await session.execute(
                select(
                    *counts,
                    func.count(durations),
                    func.coalesce(func.sum(durations), 0),
                )
            )
        ).one()
        buckets = [(str(limit), row[index]) for index, limit in enumerate(BUCKETS)]
        buckets.append(("+Inf", row[-2]))
        self.metrics.append(
            HistogramMetricFamily(f"ai_ops_{name}", description, buckets, row[-1])
        )


async def collect_metrics(session: AsyncSession) -> bytes:
    await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
    snapshot = Snapshot()
    runs = (
        await session.execute(
            select(
                func.count(AgentRun.id),
                func.count(AgentRun.id).filter(AgentRun.status != "ACTIVE"),
                func.count(AgentRun.id).filter(AgentRun.status == "FAILED"),
                func.count(AgentRun.id).filter(AgentRun.status == "ACTIVE"),
            )
        )
    ).one()
    snapshot.counter("runs_started", "Agent runs created", runs[0])
    snapshot.counter(
        "runs_completed", "Agent runs that reached a terminal state", runs[1]
    )
    snapshot.counter("runs_failed", "Agent runs that entered FAILED", runs[2])
    snapshot.metrics.append(
        GaugeMetricFamily("ai_ops_runs_active", "Active agent runs", runs[3])
    )
    models = (
        await session.execute(
            select(
                func.count(ModelCall.id),
                func.count(ModelCall.id).filter(ModelCall.status == "FAILED"),
                func.coalesce(func.sum(ModelCall.input_tokens), 0),
                func.coalesce(func.sum(ModelCall.output_tokens), 0),
            )
        )
    ).one()
    snapshot.counter("model_calls", "Committed model calls", models[0])
    snapshot.counter("model_errors", "Committed failed model calls", models[1])
    snapshot.counter(
        "model_input_tokens", "Reported model input tokens", models[2] or 0
    )
    snapshot.counter(
        "model_output_tokens", "Reported model output tokens", models[3] or 0
    )
    tools = (
        await session.execute(
            select(
                func.count(ToolExecution.id),
                func.count(ToolExecution.id).filter(ToolExecution.status == "FAILED"),
                func.count(ToolExecution.id).filter(
                    ToolExecution.result_json["policy_decision"]["outcome"].astext
                    == "DENY"
                ),
            )
        )
    ).one()
    snapshot.counter("tool_calls", "Finalized tool executions", tools[0])
    snapshot.counter("tool_errors", "Finalized failed tool executions", tools[1])
    approvals = (
        await session.execute(
            select(
                func.count(ApprovalRequest.id),
                func.count(ApprovalRequest.id).filter(
                    ApprovalRequest.status == "DENIED"
                ),
            )
        )
    ).one()
    snapshot.counter("approvals_requested", "Human approvals requested", approvals[0])
    snapshot.counter("approvals_denied", "Human approvals denied", approvals[1])
    planning_denials = await session.scalar(
        select(func.count(RunStep.id)).where(
            RunStep.step_type == "DECISION_FAILED",
            RunStep.payload_json["policy_decision"]["outcome"].astext == "DENY",
        )
    )
    snapshot.counter(
        "policy_denials", "Committed policy denials", (planning_denials or 0) + tools[2]
    )
    await snapshot.duration(
        session,
        "run_duration_seconds",
        "Time from run creation to a terminal state",
        cast(extract("epoch", AgentRun.finished_at - AgentRun.created_at), Float),
    )
    await snapshot.duration(
        session,
        "model_duration_seconds",
        "Model and decision validation duration",
        ModelCall.latency_ms / 1000,
    )
    await snapshot.duration(
        session,
        "tool_duration_seconds",
        "Finalized tool execution duration",
        cast(
            extract("epoch", ToolExecution.finished_at - ToolExecution.started_at),
            Float,
        ),
    )
    registry = CollectorRegistry()
    registry.register(snapshot)
    return generate_latest(registry)
