import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from ai_ops.api.app import create_app
from ai_ops.config import Settings
from ai_ops.persistence.database import Database


@pytest.fixture
async def database_url() -> AsyncIterator[str]:
    source = os.environ.get("AI_OPS_TEST_DATABASE_URL")
    if not source:
        pytest.skip("Set AI_OPS_TEST_DATABASE_URL to run PostgreSQL integration tests")
    url = make_url(source)
    if url.drivername != "postgresql+asyncpg":
        pytest.fail("Integration tests require postgresql+asyncpg")
    database_name = f"ai_ops_test_{uuid4().hex}"
    admin = create_async_engine(url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    async with admin.connect() as connection:
        await connection.execute(text(f'CREATE DATABASE "{database_name}"'))
    target = url.set(database=database_name).render_as_string(hide_password=False)
    try:
        environment = {**os.environ, "AI_OPS_DATABASE_URL": target}
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            env=environment,
            capture_output=True,
            text=True,
        )
        if result.returncode:
            pytest.fail(result.stderr)
        yield target
    finally:
        async with admin.connect() as connection:
            await connection.execute(
                text(f'DROP DATABASE "{database_name}" WITH (FORCE)')
            )
        await admin.dispose()


@pytest.fixture
async def client(database_url: str) -> AsyncIterator[AsyncClient]:
    database = Database(database_url)
    app = create_app(
        settings=Settings(
            database_url=database_url, model_provider="mock", openai_api_key=None
        ),
        database=database,
    )
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as http_client:
            yield http_client
