import argparse
import asyncio
from unittest.mock import patch
from uuid import UUID

import uvicorn

from ai_ops.api.app import create_app
from ai_ops.config import Settings
from ai_ops.persistence.database import Database
from ai_ops.persistence.repositories.jobs import Lease
from ai_ops.persistence.repositories.tool_executions import ToolExecutionRepository
from ai_ops.tools.base import ToolResult
from ai_ops.worker import Worker


class PausedWorker(Worker):
    async def process(self, lease: Lease) -> None:
        print(f"leased {lease.run_id}", flush=True)
        await asyncio.Event().wait()


async def run_worker(settings: Settings) -> None:
    database = Database(settings.database_url)
    try:
        assert await PausedWorker(database, settings).once()
    finally:
        await database.dispose()


def run_api(settings: Settings, socket_fd: int) -> None:
    original = ToolExecutionRepository.record

    async def pause(
        repository: ToolExecutionRepository,
        arguments: dict[str, object],
        result: ToolResult,
        run_id: UUID | None = None,
        step_id: UUID | None = None,
    ) -> None:
        await original(repository, arguments, result, run_id, step_id)
        if result.tool_name == "rollback_deployment":
            print(f"rollback saved {result.execution_id}", flush=True)
            await asyncio.Event().wait()

    with patch.object(ToolExecutionRepository, "record", pause):
        uvicorn.run(
            create_app(settings), fd=socket_fd, access_log=False, log_level="warning"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("api", "worker"))
    parser.add_argument("--socket-fd", type=int)
    args = parser.parse_args()
    settings = Settings(
        environment="test",
        model_provider="mock",
        log_level="WARNING",
        operator_token=None,
        approver_token=None,
        worker_lease_seconds=1,
    )
    if args.mode == "worker":
        asyncio.run(run_worker(settings))
    else:
        assert args.socket_fd is not None
        run_api(settings, args.socket_fd)


if __name__ == "__main__":
    main()
