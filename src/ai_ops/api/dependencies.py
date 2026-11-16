from collections.abc import AsyncIterator
from typing import Protocol, cast

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.persistence.database import Database


class DatabaseHealth(Protocol):
    async def check_connection(self) -> None:
        """Raise if the database is unavailable."""


def get_database(request: Request) -> DatabaseHealth:
    """Return the application-owned database adapter."""

    return cast(DatabaseHealth, request.app.state.database)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    database = cast(Database, request.app.state.database)
    async with database.session_factory() as session:
        yield session
