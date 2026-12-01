import asyncio
import os
import socket
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.config import Settings
from ai_ops.persistence.database import Database
from ai_ops.tools.implementations.remediation import RollbackDeployment
from ai_ops.worker import Worker
from tests.integration.test_approvals import (
    active_deployment,
    saved_run,
    step,
    waiting_run,
)
from tests.integration.test_durable_execution import (
    fresh_client,
    last_action,
    ready_to_rollback,
    service_revision,
)
from tests.integration.test_runs import advance, create_run, finish
from tests.integration.test_worker import enqueue

pytestmark = pytest.mark.integration
HARNESS = "tests.integration.faults.process_harness"


@asynccontextmanager
async def child(
    database_url: str, mode: str, listener: socket.socket | None = None
) -> AsyncIterator[asyncio.subprocess.Process]:
    args = ("--socket-fd", str(listener.fileno())) if listener else ()
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        HARNESS,
        mode,
        *args,
        env={
            **os.environ,
            "AI_OPS_DATABASE_URL": database_url,
            "AI_OPS_SIMULATOR_SCENARIO": "bad-deployment",
        },
        pass_fds=(listener.fileno(),) if listener else (),
        stdout=asyncio.subprocess.PIPE,
    )
    if listener:
        listener.close()
    try:
        yield process
    finally:
        if process.returncode is None:
            process.kill()
        await process.wait()


async def marker(process: asyncio.subprocess.Process) -> str:
    assert process.stdout is not None
    async with asyncio.timeout(12):
        return (await process.stdout.readline()).decode().strip()


async def wait_ready(client: httpx.AsyncClient) -> None:
    async with asyncio.timeout(10):
        while True:
            try:
                if (await client.get("/ready")).status_code == 200:
                    return
            except httpx.TransportError:
                pass
            await asyncio.sleep(0.03)


async def test_worker_process_death_releases_work_for_replacement(
    client: httpx.AsyncClient, database_url: str
) -> None:
    run = await enqueue(client)
    async with child(database_url, "worker") as process:
        assert await marker(process) == f"leased {run}"
        job = (await client.get(f"/runs/{run}/job")).raise_for_status().json()
        assert job["status"] == "LEASED"
        process.kill()
        await process.wait()
    database = Database(database_url)
    try:
        worker = Worker(database, Settings(environment="test", model_provider="mock"))
        async with asyncio.timeout(6):
            for _ in range(200):
                if await worker.once():
                    break
                await asyncio.sleep(0.03)
            else:
                pytest.fail("A replacement worker never acquired the expired lease")
        recovered = (await client.get(f"/runs/{run}")).raise_for_status().json()
        assert recovered["sequence_number"] == 1
        assert recovered["current_state"] == "TRIAGE"
    finally:
        await database.dispose()


async def test_api_process_death_reuses_committed_rollback(
    client: httpx.AsyncClient, database_url: str
) -> None:
    run, approval = await ready_to_rollback(client)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        async with (
            child(database_url, "api", listener) as process,
            httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}", timeout=15
            ) as remote,
        ):
            await wait_ready(remote)
            request = asyncio.create_task(step(remote, run))
            try:
                line = await marker(process)
                assert line.startswith("rollback saved ")
                process.kill()
                await process.wait()
                with pytest.raises(httpx.TransportError):
                    await request
            finally:
                if not request.done():
                    request.cancel()
                    await asyncio.gather(request, return_exceptions=True)

    async with fresh_client(database_url) as restarted:
        stored = await last_action(restarted, run)
        assert stored["id"] == line.split()[-1]
        assert stored["status"] == "SUCCEEDED"
        assert stored["attempts"] == 1
        assert await saved_run(restarted, run) == run
        assert await active_deployment(restarted) == "v41"
        resumed = await advance(restarted, run)
        assert await last_action(restarted, run) == stored
        assert await service_revision(database_url) == 1
        decided = (await restarted.get(f"/approvals/{approval['id']}")).json()
        assert decided["status"] == "CONSUMED"
        resolved = await advance(restarted, resumed)
        assert resolved["current_state"] == "RESOLVED"
        assert (await step(restarted, resolved)).status_code == 409


async def test_exception_after_uncommitted_side_effect_reverts_mutation(
    client: httpx.AsyncClient, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, _ = await ready_to_rollback(client)
    execute = RollbackDeployment.execute

    async def fail(
        tool: RollbackDeployment,
        arguments: BaseModel,
        *,
        session: AsyncSession | None = None,
        expected_version: str | None = None,
    ) -> object:
        await execute(
            tool, arguments, session=session, expected_version=expected_version
        )
        raise ConnectionError("controlled failure after mutation")

    monkeypatch.setattr(RollbackDeployment, "execute", fail)
    verifying = await advance(client, run)
    assert (await advance(client, verifying))["current_state"] == "FAILED"
    result = await last_action(client, run)
    assert result["status"] == "FAILED"
    payload = result["result_json"]
    assert isinstance(payload, dict) and payload["error"]["code"] == "INTERNAL_ERROR"
    assert await active_deployment(client) == "v42"
    assert await service_revision(database_url) == 0


async def test_duplicate_steps_approvals_and_terminal_resumes_conflict(
    client: httpx.AsyncClient,
) -> None:
    healthy = await create_run(client, service="payment-service")
    results = await asyncio.gather(step(client, healthy), step(client, healthy))
    assert sorted(result.status_code for result in results) == [200, 409]
    resolved = await finish(client, await saved_run(client, healthy))
    assert resolved["current_state"] == "RESOLVED"
    assert (await step(client, resolved)).status_code == 409

    _, approval = await waiting_run(client)
    path = f"/approvals/{approval['id']}/deny"
    decisions = await asyncio.gather(client.post(path), client.post(path))
    assert sorted(result.status_code for result in decisions) == [200, 409]
