import asyncio
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from ai_ops.persistence.database import Database


@asynccontextmanager
async def evaluation_database(source: str) -> AsyncIterator[Database]:
    url = make_url(source)
    if url.drivername != "postgresql+asyncpg":
        raise ValueError("Evaluation requires a postgresql+asyncpg database URL")
    name = f"ai_ops_eval_{uuid4().hex}"
    admin = create_async_engine(url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        async with admin.connect() as connection:
            await connection.execute(text(f'CREATE DATABASE "{name}"'))
        target = url.set(database=name).render_as_string(hide_password=False)
        try:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "alembic",
                "upgrade",
                "head",
                env={**os.environ, "AI_OPS_DATABASE_URL": target},
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                _, errors = await process.communicate()
            finally:
                if process.returncode is None:
                    process.terminate()
                    await process.wait()
            if process.returncode != 0:
                raise RuntimeError(
                    "Cannot migrate temporary evaluation database"
                    + (f"\n{errors.decode(errors='replace')}" if errors else "")
                )
            database = Database(target)
            try:
                yield database
            finally:
                await database.dispose()
        finally:
            async with admin.connect() as connection:
                await connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    finally:
        await admin.dispose()
