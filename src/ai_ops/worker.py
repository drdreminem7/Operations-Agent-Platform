import asyncio
import signal
from contextlib import suppress

from ai_ops.agent.engine import AgentEngine, RunConflictError
from ai_ops.config import Settings, get_settings
from ai_ops.models.providers import ModelProviders
from ai_ops.persistence.database import Database
from ai_ops.persistence.repositories.jobs import JobQueue, Lease
from ai_ops.telemetry import Telemetry, configure_events, event, parent_context, span
from ai_ops.tools.bootstrap import build_tool_executor


class Worker:
    def __init__(
        self, database: Database, settings: Settings, telemetry: Telemetry | None = None
    ) -> None:
        self.database = database
        self.settings = settings
        self.telemetry = telemetry
        self.providers = ModelProviders(settings)
        self.executor = build_tool_executor(
            allow_low_risk_writes=settings.allow_low_risk_writes,
            scenario=settings.simulator_scenario,
            sessions=database.session_factory,
        )

    async def once(self) -> bool:
        async with self.database.session_factory.begin() as session:
            lease = await JobQueue(session).claim(self.settings.worker_lease_seconds)
        if lease is None:
            return False
        if self.telemetry is None:
            await self.process(lease)
        else:
            with (
                self.telemetry.activate(),
                span(
                    "worker.step", context=parent_context(lease.traceparent)
                ) as operation,
            ):
                operation.set_attribute("run.id", str(lease.run_id))
                await self.process(lease)
        return True

    async def process(self, lease: Lease) -> None:
        pulse = asyncio.create_task(self.heartbeat(lease))
        error = None
        try:
            async with self.database.session_factory() as session:
                await AgentEngine(
                    session,
                    self.executor,
                    self.providers,
                    action_sessions=self.database.action_sessions,
                ).step(lease.run_id, lease.sequence, lease_token=lease.token)
        except RunConflictError:
            error = "RunConflict"
        except Exception as exc:
            error = type(exc).__name__[:100]
        finally:
            pulse.cancel()
            with suppress(asyncio.CancelledError):
                await pulse
        with span("persistence.job"):
            async with self.database.session_factory.begin() as session:
                await JobQueue(session).finish(lease, error)
        event("worker.step.completed", run_id=str(lease.run_id), error_code=error)

    async def heartbeat(self, lease: Lease) -> None:
        while True:
            await asyncio.sleep(self.settings.worker_lease_seconds / 3)
            try:
                async with self.database.session_factory.begin() as session:
                    active = await JobQueue(session).heartbeat(
                        lease, self.settings.worker_lease_seconds
                    )
                if not active:
                    return
            except Exception as exc:
                event(
                    "worker.heartbeat.failed",
                    run_id=str(lease.run_id),
                    error_code=type(exc).__name__,
                )

    async def poll(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                if await self.once():
                    continue
            except Exception as exc:
                event("worker.poll.failed", error_code=type(exc).__name__)
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self.settings.worker_poll_seconds)

    async def run(self, stop: asyncio.Event) -> None:
        async with asyncio.TaskGroup() as group:
            for _ in range(self.settings.worker_concurrency):
                group.create_task(self.poll(stop))


async def main() -> None:
    settings = get_settings()
    configure_events(settings.log_level)
    endpoint = settings.trace_endpoint
    telemetry = Telemetry("ai-ops-worker", str(endpoint) if endpoint else None)
    database = Database(settings.database_url)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stop.set)
    try:
        await Worker(database, settings, telemetry).run(stop)
    finally:
        await database.dispose()
        await asyncio.to_thread(telemetry.close)


if __name__ == "__main__":
    asyncio.run(main())
