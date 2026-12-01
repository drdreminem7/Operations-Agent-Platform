import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Protocol

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from ai_ops import __version__
from ai_ops.api.routes.approvals import router as approvals_router
from ai_ops.api.routes.health import router as health_router
from ai_ops.api.routes.incidents import router as incidents_router
from ai_ops.api.routes.metrics import router as metrics_router
from ai_ops.api.routes.runs import router as runs_router
from ai_ops.api.routes.tools import router as tools_router
from ai_ops.api.security import SecureHTTP, credentials, invalid_request
from ai_ops.api.telemetry import ObserveHTTP
from ai_ops.config import Settings, get_settings
from ai_ops.models.providers import ModelProviders
from ai_ops.persistence.database import Database
from ai_ops.telemetry import Telemetry, configure_events
from ai_ops.tools.bootstrap import build_tool_executor


class ApplicationDatabase(Protocol):
    async def check_connection(self) -> None:
        """Raise if the database is unavailable."""

    async def dispose(self) -> None:
        """Release database resources."""


def create_app(
    settings: Settings | None = None,
    database: ApplicationDatabase | None = None,
    model_providers: ModelProviders | None = None,
) -> FastAPI:
    resolved_settings = settings or get_settings()
    tokens = credentials(resolved_settings)
    resolved_database = database or Database(resolved_settings.database_url)

    endpoint = resolved_settings.trace_endpoint
    telemetry = Telemetry("ai-ops-api", str(endpoint) if endpoint else None)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.database = resolved_database
        configure_events(resolved_settings.log_level)
        try:
            yield
        finally:
            await resolved_database.dispose()
            await asyncio.to_thread(telemetry.close)

    application = FastAPI(
        title="AI Operations Agent Platform",
        version=__version__,
        lifespan=lifespan,
    )

    application.add_exception_handler(RequestValidationError, invalid_request)
    application.add_middleware(SecureHTTP, tokens=tokens, settings=resolved_settings)
    application.add_middleware(ObserveHTTP, telemetry=telemetry)

    application.state.telemetry = telemetry
    application.state.database = resolved_database
    application.state.tool_executor = build_tool_executor(
        allow_low_risk_writes=resolved_settings.allow_low_risk_writes,
        scenario=resolved_settings.simulator_scenario,
        sessions=resolved_database.session_factory
        if isinstance(resolved_database, Database)
        else None,
    )
    application.state.model_providers = model_providers or ModelProviders(
        resolved_settings
    )
    application.include_router(health_router)
    application.include_router(metrics_router)
    application.include_router(incidents_router)
    application.include_router(tools_router)
    application.include_router(runs_router)
    application.include_router(approvals_router)
    return application


app = create_app()
