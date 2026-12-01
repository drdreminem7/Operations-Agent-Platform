import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert

from ai_ops.config import get_settings
from ai_ops.persistence.database import Database
from ai_ops.persistence.models import Incident


async def seed(explain: bool) -> None:
    database = Database(get_settings().database_url)
    origin = datetime(2026, 11, 12, 8, tzinfo=UTC)
    rows = [
        {
            "id": uuid5(NAMESPACE_URL, f"ai-ops/sample-incident/{index}"),
            "title": f"Sample incident {index + 1}",
            "service": ["checkout-api", "payment-service", "worker-service"][index % 3],
            "severity": ["SEV1", "SEV2", "SEV3", "SEV4"][index % 4],
            "description": "Synthetic incident for development and query analysis.",
            "status": "OPEN",
            "started_at": origin + timedelta(minutes=index),
        }
        for index in range(50)
    ]
    try:
        async with database.session_factory.begin() as session:
            statement = (
                insert(Incident)
                .values(rows)
                .on_conflict_do_nothing(index_elements=["id"])
            )
            await session.execute(statement)
        print("Ensured 50 sample incidents exist; existing records were preserved.")
        if explain:
            async with database.engine.connect() as connection:
                result = await connection.execute(
                    text(
                        "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "
                        "SELECT * FROM incidents WHERE service = :service "
                        "ORDER BY created_at DESC, id DESC LIMIT 20"
                    ),
                    {"service": "checkout-api"},
                )
                print(json.dumps(result.scalar_one(), indent=2))
    finally:
        await database.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--explain", action="store_true")
    asyncio.run(seed(parser.parse_args().explain))
