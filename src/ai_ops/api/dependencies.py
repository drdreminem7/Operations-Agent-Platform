"""FastAPI dependency providers."""

from typing import Protocol, cast

from fastapi import Request


class DatabaseHealth(Protocol):
    """Small interface required by the readiness endpoint."""

    async def check_connection(self) -> None:
        """Raise if the database is unavailable."""


def get_database(request: Request) -> DatabaseHealth:
    """Return the application-owned database adapter."""

    return cast(DatabaseHealth, request.app.state.database)
