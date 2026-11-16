import asyncio
import os
import subprocess
import sys
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from ai_ops.api.app import create_app
from ai_ops.api.schemas.incidents import IncidentCreate
from ai_ops.config import Settings
from ai_ops.persistence.database import Database
from ai_ops.persistence.models import Incident
from ai_ops.persistence.repositories.incidents import IncidentRepository

pytestmark = pytest.mark.integration


def payload(service: str = "checkout-api") -> dict[str, str]:
    return {
        "title": "Checkout latency increased",
        "service": service,
        "severity": "SEV2",
        "description": "p95 latency increased after deployment",
        "started_at": "2026-11-12T10:00:00+02:00",
    }


async def test_create_commits_and_survives_new_application(
    client: AsyncClient, database_url: str
) -> None:
    response = await client.post("/incidents", json=payload())
    assert response.status_code == 201
    incident = response.json()
    assert incident["status"] == "OPEN"
    assert incident["created_at"] == incident["updated_at"]
    assert incident["started_at"].startswith("2026-11-12T08:00:00")
    location = response.headers["location"]
    database = Database(database_url)
    app = create_app(settings=Settings(database_url=database_url), database=database)
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://new-process"
        ) as new_client:
            fetched = await new_client.get(location)
            assert fetched.status_code == 200
            assert fetched.json() == incident


async def test_patch_updates_only_supplied_fields(client: AsyncClient) -> None:
    created = (await client.post("/incidents", json=payload())).json()
    updated = await client.patch(
        f"/incidents/{created['id']}", json={"status": "INVESTIGATING"}
    )
    assert updated.status_code == 200
    data = updated.json()
    assert data["status"] == "INVESTIGATING"
    assert data["title"] == created["title"]
    assert data["created_at"] == created["created_at"]
    assert data["updated_at"] > created["updated_at"]
    fetched = await client.get(f"/incidents/{created['id']}")
    assert fetched.json() == data


async def test_list_filters_and_paginates(client: AsyncClient) -> None:
    await client.post("/incidents", json=payload("payment-service"))
    first = (await client.post("/incidents", json=payload())).json()
    second = (await client.post("/incidents", json=payload())).json()
    page = await client.get("/incidents?service=checkout-api&limit=1")
    assert page.status_code == 200
    assert page.json()["items"][0]["id"] == second["id"]
    next_page = await client.get("/incidents?service=checkout-api&limit=1&offset=1")
    assert next_page.json()["items"][0]["id"] == first["id"]
    empty = await client.get("/incidents?status=RESOLVED&severity=SEV1")
    assert empty.json()["items"] == []


async def test_invalid_requests_and_missing_incidents(client: AsyncClient) -> None:
    missing = f"/incidents/{uuid4()}"
    assert (await client.get(missing)).status_code == 404
    assert (await client.patch(missing, json={"title": "Missing"})).status_code == 404
    assert (await client.get("/incidents/not-a-uuid")).status_code == 422
    for query in ["limit=0", "limit=101", "offset=-1", "status=INVALID"]:
        assert (await client.get(f"/incidents?{query}")).status_code == 422
    changes: list[dict[str, object]] = [
        {"title": " "},
        {"severity": "SEV9"},
        {"started_at": "2026-11-12T10:00:00"},
        {"unexpected": True},
    ]
    for change in changes:
        response = await client.post("/incidents", json={**payload(), **change})
        assert response.status_code == 422
    assert (await client.get("/incidents")).json()["items"] == []


async def test_invalid_patch_does_not_change_record(client: AsyncClient) -> None:
    original = (await client.post("/incidents", json=payload())).json()
    path = f"/incidents/{original['id']}"
    for change in [{}, {"title": None}, {"title": "New", "severity": "BAD"}]:
        assert (await client.patch(path, json=change)).status_code == 422
        assert (await client.get(path)).json() == original


async def test_database_rejects_invalid_severity(database_url: str) -> None:
    database = Database(database_url)
    try:
        async with database.engine.connect() as connection:
            with pytest.raises(IntegrityError):
                await connection.execute(
                    text(
                        "INSERT INTO incidents "
                        "(id, title, service, severity, description, started_at) "
                        "VALUES (:id, 'Incident', 'checkout-api', "
                        "'BAD', 'Failure', now())"
                    ),
                    {"id": uuid4()},
                )
            await connection.rollback()
            assert await connection.scalar(text("SELECT count(*) FROM incidents")) == 0
    finally:
        await database.dispose()


async def test_migration_matches_models_and_reverses(database_url: str) -> None:
    environment = {**os.environ, "AI_OPS_DATABASE_URL": database_url}
    for arguments in [("check",), ("downgrade", "base"), ("upgrade", "head")]:
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "alembic", *arguments],
            env=environment,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr + result.stdout


async def test_concurrent_patches_preserve_distinct_fields(client: AsyncClient) -> None:
    original = (await client.post("/incidents", json=payload())).json()
    path = f"/incidents/{original['id']}"
    responses = await asyncio.gather(
        client.patch(path, json={"title": "Confirmed latency"}),
        client.patch(path, json={"status": "INVESTIGATING"}),
    )
    assert all(response.status_code == 200 for response in responses)
    final = (await client.get(path)).json()
    assert final["title"] == "Confirmed latency"
    assert final["status"] == "INVESTIGATING"


async def test_error_after_flush_rolls_back_insert(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_create = IncidentRepository.create

    async def fail_after_flush(
        repository: IncidentRepository, data: IncidentCreate
    ) -> Incident:
        await original_create(repository, data)
        raise RuntimeError("Simulated failure after insert")

    monkeypatch.setattr(IncidentRepository, "create", fail_after_flush)
    with pytest.raises(RuntimeError, match="Simulated failure"):
        await client.post("/incidents", json=payload())
    assert (await client.get("/incidents")).json()["items"] == []


async def test_sample_seed_is_repeatable_and_query_plan_runs(database_url: str) -> None:
    environment = {**os.environ, "AI_OPS_DATABASE_URL": database_url}
    for _ in range(2):
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "scripts/seed_incidents.py", "--explain"],
            env=environment,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        assert '"Actual Rows": 17' in result.stdout
    print(result.stdout)
    database = Database(database_url)
    try:
        async with database.engine.connect() as connection:
            assert await connection.scalar(text("SELECT count(*) FROM incidents")) == 50
    finally:
        await database.dispose()
