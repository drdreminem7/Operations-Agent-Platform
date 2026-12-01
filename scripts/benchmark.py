import argparse
import asyncio
import json
import math
import os
import platform
import resource
import subprocess
import sys
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from time import perf_counter, process_time
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy import insert, select, text

from ai_ops.api.app import create_app
from ai_ops.api.schemas.runs import RunResponse
from ai_ops.config import Settings
from ai_ops.domain.budgets import RunBudget
from ai_ops.domain.runs import RunState
from ai_ops.evaluation.database import evaluation_database
from ai_ops.persistence.database import Database
from ai_ops.persistence.models import (
    AgentRun,
    Incident,
    ModelCall,
    RunStep,
    ToolExecution,
)
from ai_ops.persistence.repositories.runs import RunRepository
from ai_ops.simulator.catalog import Scenario
from ai_ops.tools.base import ToolResult
from ai_ops.tools.bootstrap import build_tool_executor
from ai_ops.worker import Worker

INCIDENT = {
    "title": "Synthetic benchmark",
    "service": "payment-service",
    "severity": "SEV2",
    "description": "Perf measurement with fixed simulator inputs",
    "started_at": "2026-11-12T08:00:00Z",
}


def summarize(latencies: list[float], seconds: float) -> dict[str, int | float]:
    ordered = sorted(value * 1000 for value in latencies)
    return {
        "samples": len(ordered),
        "p50_ms": median(ordered),
        "p95_ms": ordered[math.ceil(0.95 * len(ordered)) - 1],
        "p99_ms": ordered[math.ceil(0.99 * len(ordered)) - 1],
        "operations_per_second": len(ordered) / seconds,
    }


async def measure(
    count: int, concurrency: int, operation: Callable[[int], Awaitable[None]]
) -> dict[str, int | float]:
    await operation(0)
    latencies = []
    next_index = iter(range(1, count + 1))

    async def slot() -> None:
        for index in next_index:
            start = perf_counter()
            await operation(index)
            latencies.append(perf_counter() - start)

    start = perf_counter()
    async with asyncio.TaskGroup() as group:
        for _ in range(concurrency):
            group.create_task(slot())
    return summarize(latencies, perf_counter() - start)


async def select_one(database: Database) -> None:
    async with database.session_factory() as session:
        assert await session.scalar(select(1)) == 1


async def create_incident(client: AsyncClient, service: str) -> UUID:
    response = await client.post("/incidents", json={**INCIDENT, "service": service})
    return UUID(response.raise_for_status().json()["id"])


async def create_run(
    client: AsyncClient,
    incident: UUID,
    provider: str = "mock",
    *,
    background: bool = False,
) -> RunResponse:
    response = await client.post(
        f"/incidents/{incident}/runs",
        json={
            "background": background,
            "model_provider": provider,
        },
    )
    return RunResponse.model_validate(response.raise_for_status().json())


async def advance(client: AsyncClient, run: RunResponse) -> RunResponse:
    response = await client.post(
        f"/runs/{run.id}/step", json={"expected_sequence_number": run.sequence_number}
    )
    return RunResponse.model_validate(response.raise_for_status().json())


async def context_run(database: Database, rows: int) -> UUID:
    async with database.session_factory.begin() as session:
        incident = Incident(
            title=str(INCIDENT["title"]),
            service=str(INCIDENT["service"]),
            severity="SEV2",
            description=str(INCIDENT["description"]),
            started_at=datetime.fromisoformat(str(INCIDENT["started_at"])),
        )
        session.add(incident)
        await session.flush()
        run = AgentRun(
            incident_id=incident.id,
            incident_snapshot_json=INCIDENT,
            current_state=RunState.PLAN,
            status="ACTIVE",
            sequence_number=rows - 1,
            max_steps=100,
        )
        session.add(run)
        await session.flush()
        now = datetime.now(UTC)
        receipt = ToolResult(
            execution_id=uuid4(),
            tool_name="search_logs",
            status="SUCCEEDED",
            started_at=now - timedelta(milliseconds=2),
            finished_at=now,
            duration_ms=2,
            output={
                "entries": [{"message": "Synthetic log text " * 12} for _ in range(10)]
            },
        ).model_dump(mode="json")
        await session.execute(
            insert(RunStep),
            [
                {
                    "run_id": run.id,
                    "sequence_number": index,
                    "state_before": RunState.PLAN,
                    "state_after": RunState.PLAN,
                    "step_type": "TOOL_EXECUTED" if index % 8 == 6 else "TRANSITION",
                    "reason": "Synthetic context profile entry",
                    "payload_json": {"tool_result": receipt} if index % 8 == 6 else {},
                }
                for index in range(rows)
            ],
        )
        return run.id


async def context_measurement(
    database: Database, count: int, concurrency: int, rows: int
) -> dict[str, object]:
    run_id = await context_run(database, rows)
    async with database.session_factory() as session:
        run = await session.get(AgentRun, run_id)
        assert run is not None
        context = await RunRepository(session).context(run)
        expected = len(context.evidence)

    async def read_context(_: int) -> None:
        async with database.session_factory() as session:
            assert run is not None
            rebuilt = await RunRepository(session).context(run)
            assert len(rebuilt.evidence) == expected

    return {
        "history_rows": rows,
        "evidence_rows": expected,
        "concurrency": concurrency,
        **await measure(count, concurrency, read_context),
    }


async def completed(client: AsyncClient, run: RunResponse, seconds: int) -> RunResponse:
    async with asyncio.timeout(seconds):
        while run.status == "ACTIVE":
            await asyncio.sleep(0.01)
            response = await client.get(f"/runs/{run.id}")
            run = RunResponse.model_validate(response.raise_for_status().json())
        return run


async def worker_measurement(
    database: Database,
    settings: Settings,
    client: AsyncClient,
    count: int,
    provider: str,
) -> dict[str, int | float]:
    worker = Worker(database, settings)
    incident = await create_incident(client, "payment-service")
    stop = asyncio.Event()
    available = asyncio.create_task(worker.run(stop))
    try:

        async def run_work(_: int) -> None:
            run = await create_run(client, incident, provider, background=True)
            result = await completed(client, run, 120)
            if result.current_state != RunState.RESOLVED:
                raise RuntimeError(
                    f"{provider} benchmark ended in {result.current_state}"
                    f" ({result.summary})"
                )

        return await measure(count, settings.worker_concurrency, run_work)
    finally:
        stop.set()
        await available


async def checkout_measurement(client: AsyncClient) -> dict[str, float]:
    incident = await create_incident(client, "checkout-api")
    run = await create_run(client, incident)
    start = perf_counter()
    while run.status == "ACTIVE" and run.current_state != RunState.AWAITING_APPROVAL:
        run = await advance(client, run)
    if run.current_state != RunState.AWAITING_APPROVAL:
        raise RuntimeError("The checkout benchmark did not request approval")
    paused = perf_counter()
    approvals = (await client.get("/approvals/pending")).raise_for_status().json()
    approval = next(item for item in approvals if item["run_id"] == str(run.id))
    await asyncio.sleep(0.2)
    (await client.post(f"/approvals/{approval['id']}/approve")).raise_for_status()
    resumed = perf_counter()
    run = RunResponse.model_validate(
        (await client.get(f"/runs/{run.id}")).raise_for_status().json()
    )
    while run.status == "ACTIVE":
        run = await advance(client, run)
    if run.current_state != RunState.RESOLVED:
        raise RuntimeError(f"Checkout benchmark ended in {run.current_state}")
    finish = perf_counter()
    return {
        "approval_wait_ms": (resumed - paused) * 1000,
        "runtime_excluding_approval_ms": ((paused - start) + (finish - resumed)) * 1000,
        "runtime_including_approval_ms": (finish - start) * 1000,
    }


async def database_statistics(database: Database) -> dict[str, int]:
    async with database.session_factory() as session:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT xact_commit, xact_rollback, blks_hit, blks_read, "
                        "tup_inserted, numbackends, "
                        "pg_database_size(datname) AS size_bytes "
                        "FROM pg_stat_database WHERE datname = current_database()"
                    )
                )
            )
            .mappings()
            .one()
        )
        return {key: int(value) for key, value in row.items()}


async def recorded_model_and_tool_latencies(database: Database) -> dict[str, object]:
    async with database.session_factory() as session:
        models = (
            await session.execute(
                select(ModelCall.provider, ModelCall.latency_ms).order_by(
                    ModelCall.provider
                )
            )
        ).all()
        tools = (
            await session.execute(
                select(ToolExecution.started_at, ToolExecution.finished_at)
            )
        ).all()
        model_latencies: dict[str, list[float]] = {}
        for provider, elapsed in models:
            model_latencies.setdefault(provider, []).append(elapsed / 1000)
        tool_latencies = [(end - start).total_seconds() for start, end in tools]
    return {
        "model": {
            key: latencies_only(values) for key, values in model_latencies.items()
        },
        "tool": latencies_only(tool_latencies),
    }


def latencies_only(values: list[float]) -> dict[str, float | int]:
    result = summarize(values, 1)
    del result["operations_per_second"]
    return result


async def run(options: argparse.Namespace) -> dict[str, object]:
    settings = Settings(
        environment="test",
        model_provider="mock",
        operator_token=None,
        approver_token=None,
        trace_endpoint=None,
        log_level="WARNING",
        worker_concurrency=options.concurrency,
        worker_poll_seconds=0.01,
        simulator_scenario=Scenario.BAD_DEPLOYMENT,
        run_budget=RunBudget(),
    )
    measurements: dict[str, object] = {}
    async with evaluation_database(settings.database_url) as database:
        settings = settings.model_copy(
            update={
                "database_url": database.engine.url.render_as_string(
                    hide_password=False
                )
            }
        )
        stats_before = await database_statistics(database)
        started = perf_counter()
        cpu_start = process_time()
        measurements["context"] = await context_measurement(
            database, options.samples, options.concurrency, options.history_rows
        )
        if not options.context_only:
            app = create_app(settings, database)
            async with (
                app.router.lifespan_context(app),
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://benchmark"
                ) as client,
            ):
                healthy = await create_incident(client, "payment-service")
                runs = [
                    await create_run(client, healthy)
                    for _ in range(options.samples + 1)
                ]
                executor = build_tool_executor()

                async def api(_: int) -> None:
                    (await client.get("/tools")).raise_for_status()

                async def sql(_: int) -> None:
                    await select_one(database)

                async def state(index: int) -> None:
                    assert (
                        await advance(client, runs[index])
                    ).current_state == RunState.TRIAGE

                async def tool(_: int) -> None:
                    result = await executor.execute(
                        "get_service_health", {"service_name": "payment-service"}
                    )
                    assert result.status == "SUCCEEDED"

                for name, operation in (
                    ("api_tools", api),
                    ("sql_select_one", sql),
                    ("new_to_triage", state),
                    ("tool_executor", tool),
                ):
                    measurements[name] = await measure(
                        options.samples, options.concurrency, operation
                    )
                measurements["worker_mock"] = await worker_measurement(
                    database, settings, client, options.runs, "mock"
                )
                measurements["checkout"] = await checkout_measurement(client)
                if options.ollama_runs:
                    live = settings.model_copy(update={"worker_concurrency": 1})
                    measurements["worker_ollama"] = await worker_measurement(
                        database, live, client, options.ollama_runs, "ollama"
                    )
                measurements[
                    "recorded_latencies"
                ] = await recorded_model_and_tool_latencies(database)
        elapsed = perf_counter() - started
        stats_after = await database_statistics(database)
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return {
            "machine": {
                "system": platform.platform(),
                "machine": platform.machine(),
                "logical_cpus": os.cpu_count(),
                "hardware_model": (
                    await asyncio.to_thread(
                        subprocess.check_output, ["sysctl", "-n", "hw.model"], text=True
                    )
                ).strip()
                if sys.platform == "darwin"
                else None,
            },
            "concurrency": options.concurrency,
            "python_cpu_seconds": process_time() - cpu_start,
            "python_peak_rss_bytes": peak if sys.platform == "darwin" else peak * 1024,
            "wall_seconds": elapsed,
            "postgres": {
                "before": stats_before,
                "after": stats_after,
            },
            "measurements": measurements,
        }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Measure the simulator in an isolated database"
    )
    parser.add_argument("--samples", type=int, default=120)
    parser.add_argument("--runs", type=int, default=16)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--history-rows", type=int, default=90)
    parser.add_argument("--context-only", action="store_true")
    parser.add_argument("--ollama-runs", type=int, default=0)
    parser.add_argument("--output", type=Path)
    options = parser.parse_args()
    if not (
        1 <= options.concurrency <= 8
        and 8 <= options.history_rows <= 100
        and options.samples > 0
        and options.runs > 0
        and options.ollama_runs >= 0
    ):
        parser.error(
            "Use positive sample counts, 1 to 8 workers and 8 to 100 history rows"
        )
    output = json.dumps(asyncio.run(run(options)), indent=2) + "\n"
    if options.output:
        options.output.write_text(output)
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
