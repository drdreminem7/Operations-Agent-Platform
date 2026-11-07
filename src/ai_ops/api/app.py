"""FastAPI application factory and ASGI entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Protocol

from fastapi import FastAPI

from ai_ops import __version__
from ai_ops.api.routes.health import router as health_router
from ai_ops.config import Settings, get_settings
from ai_ops.persistence.database import Database


class ApplicationDatabase(Protocol):
    """Database lifecycle used by the application factory."""

    async def check_connection(self) -> None:
        """Raise if the database is unavailable."""

    async def dispose(self) -> None:
        """Release database resources."""


def create_app(
    settings: Settings | None = None,
    database: ApplicationDatabase | None = None,
) -> FastAPI:
    """Create an application with injectable process-level dependencies."""

    resolved_settings = settings or get_settings()
    resolved_database = database or Database(resolved_settings.database_url)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.database = resolved_database
        yield
        await resolved_database.dispose()

    application = FastAPI(
        title="AI Operations Agent Platform",
        version=__version__,
        lifespan=lifespan,
    )
    application.state.database = resolved_database
    application.include_router(health_router)
    return application


app = create_app()
