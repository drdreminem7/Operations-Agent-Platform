import asyncio
from datetime import timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient

from ai_ops.agent.engine import AgentEngine
from ai_ops.config import Settings
from ai_ops.persistence.database import Database
from ai_ops.persistence.models import RunJob
from ai_ops.persistence.repositories.jobs import JobQueue
from ai_ops.worker import Worker

pytestmark = pytest.mark.integration


async def enqueue(client: AsyncClient) -> str:
    incident = (
        (
            await client.post(
                "/incidents",
                json={
                    "title": "Checkout latency",
                    "service": "checkout-api",
                    "severity": "SEV2",
                    "description": "checkout slowed after a deployment",
                    "started_at": "2026-11-12T08:00:00Z",
                },
            )
        )
        .raise_for_status()
        .json()
    )
    run = (
        (
            await client.post(
                f"/incidents/{incident['id']}/runs",
                json={"background": True, "model_provider": "mock"},
            )
        )
        .raise_for_status()
        .json()
    )
    return str(run["id"])


async def test_worker_pauses_then_resumes_after_approval(
    client: AsyncClient,
    database_url: str,
) -> None:
    run = await enqueue(client)
    assert (
        await client.post(f"/runs/{run}/step", json={"expected_sequence_number": 0})
    ).status_code == 409
    database = Database(database_url)
    try:
        worker = Worker(database, Settings(model_provider="mock"))
        for _ in range(19):
            assert await worker.once()
        assert (await client.get(f"/runs/{run}/job")).json()["status"] == "PAUSED"
        assert not await worker.once()
        approval = (await client.get("/approvals/pending")).json()[0]
        assert (
            await client.post(f"/approvals/{approval['id']}/approve")
        ).status_code == 200
        for _ in range(3):
            assert await worker.once()
        assert (await client.get(f"/runs/{run}")).json()["current_state"] == "RESOLVED"
        assert (await client.get(f"/runs/{run}/job")).json()["status"] == "DONE"
    finally:
        await database.dispose()


async def test_concurrent_claim_and_expired_lease_fencing(
    client: AsyncClient,
    database_url: str,
) -> None:
    run = await enqueue(client)
    database = Database(database_url)
    try:

        async def claim() -> object:
            async with database.session_factory.begin() as session:
                return await JobQueue(session).claim(30)

        claims = await asyncio.gather(claim(), claim())
        assert sum(lease is not None for lease in claims) == 1
        async with database.session_factory.begin() as session:
            job = await session.get(RunJob, UUID(run))
            assert job is not None and job.leased_until is not None
            previous = job.lease_token
            job.leased_until -= timedelta(minutes=1)
        assert previous is not None
        worker = Worker(database, Settings(model_provider="mock"))
        assert await worker.once()
        async with database.session_factory() as session:
            assert not await JobQueue(session).valid(UUID(run), previous)
        assert (await client.get(f"/runs/{run}")).json()["sequence_number"] == 1
    finally:
        await database.dispose()


async def test_worker_backoff_and_operator_retry(
    client: AsyncClient,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = await enqueue(client)

    async def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("private text")

    monkeypatch.setattr(AgentEngine, "step", fail)
    database = Database(database_url)
    try:
        worker = Worker(database, Settings(model_provider="mock"))
        for attempt in range(1, 6):
            assert await worker.once()
            job = (await client.get(f"/runs/{run}/job")).json()
            assert job["failures"] == attempt
            assert job["last_error"] == "RuntimeError"
            assert not await worker.once()
            if attempt < 5:
                async with database.session_factory.begin() as session:
                    stored = await session.get(RunJob, UUID(run))
                    assert stored is not None
                    stored.available_at -= timedelta(minutes=1)
        assert job["status"] == "DEAD"
        response = await client.post(f"/runs/{run}/job/retry")
        assert response.json()["status"] == "READY"
        assert response.json()["failures"] == 0
    finally:
        await database.dispose()
