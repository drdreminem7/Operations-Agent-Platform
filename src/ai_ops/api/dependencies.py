from collections.abc import AsyncIterator
from typing import Annotated, Protocol, cast

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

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


def get_action_sessions(request: Request) -> async_sessionmaker[AsyncSession]:
    return cast(Database, request.app.state.database).action_sessions


ActionSessions = Annotated[
    async_sessionmaker[AsyncSession], Depends(get_action_sessions)
]
