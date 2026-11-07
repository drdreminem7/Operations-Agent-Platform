"""Tests for liveness and readiness behavior."""

from httpx import ASGITransport, AsyncClient

from ai_ops.api.app import create_app


class HealthyDatabase:
    """Database test double that accepts readiness checks."""

    async def check_connection(self) -> None:
        return None

    async def dispose(self) -> None:
        return None


class UnavailableDatabase:
    """Database test double that simulates an outage."""

    async def check_connection(self) -> None:
        raise ConnectionError("database unavailable")

    async def dispose(self) -> None:
        return None


async def test_health_returns_200_without_checking_database() -> None:
    app = create_app(database=UnavailableDatabase())

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.0.1"}


async def test_readiness_returns_200_when_database_is_available() -> None:
    app = create_app(database=HealthyDatabase())

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "version": "0.0.1"}


async def test_readiness_returns_503_when_database_is_unavailable() -> None:
    app = create_app(database=UnavailableDatabase())

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database is unavailable"}
