"""Async SQLAlchemy engine lifecycle and readiness checks."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


class Database:
    """Own the SQLAlchemy engine used by the application process."""

    def __init__(self, database_url: str) -> None:
        self._engine: AsyncEngine = create_async_engine(
            database_url,
            pool_pre_ping=True,
        )

    @property
    def engine(self) -> AsyncEngine:
        """Expose the engine for repositories and migration-aware adapters."""

        return self._engine

    async def check_connection(self) -> None:
        """Raise when PostgreSQL cannot serve a trivial query."""

        async with self._engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    async def dispose(self) -> None:
        """Close pooled connections during application shutdown."""

        await self._engine.dispose()
