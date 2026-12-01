from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ai_ops.persistence.models import SimulatorService
from ai_ops.simulator.environment import (
    ServiceHealth,
    ServiceSnapshot,
    SimulatorEnvironment,
)


class PostgresSimulator(SimulatorEnvironment):
    def __init__(
        self,
        services: tuple[ServiceSnapshot, ...],
        deployment_health: dict[tuple[str, str], ServiceHealth],
        sessions: async_sessionmaker[AsyncSession],
        namespace: str | None = None,
    ) -> None:
        super().__init__(services, deployment_health)
        self.sessions = sessions
        self.namespace = namespace

    @asynccontextmanager
    async def _transaction(
        self, session: AsyncSession | None
    ) -> AsyncIterator[AsyncSession]:
        if session is not None:
            yield session
        else:
            async with self.sessions.begin() as transaction:
                yield transaction

    async def _load(
        self, session: AsyncSession, service_name: str, *, lock: bool = False
    ) -> SimulatorService:
        key = self.storage_key(service_name)
        query = select(SimulatorService).where(SimulatorService.service_name == key)
        if lock:
            query = query.with_for_update()
        stored = await session.scalar(query.execution_options(populate_existing=True))
        if stored is None:
            snapshot = self._fixture(service_name)
            await session.execute(
                insert(SimulatorService)
                .values(
                    service_name=key,
                    generation=uuid4(),
                    snapshot_json=snapshot.model_dump(mode="json"),
                )
                .on_conflict_do_nothing(index_elements=[SimulatorService.service_name])
            )
            stored = (await session.execute(query)).scalar_one()
        return stored

    def storage_key(self, service_name: str) -> str:
        return f"{self.namespace}:{service_name}" if self.namespace else service_name

    async def get_service(
        self, service_name: str, session: AsyncSession | None = None
    ) -> ServiceSnapshot:
        async with self._transaction(session) as transaction:
            stored = await self._load(transaction, service_name)
            return ServiceSnapshot.model_validate(stored.snapshot_json)

    async def restart_service(
        self, service_name: str, session: AsyncSession | None = None
    ) -> int:
        async with self._transaction(session) as transaction:
            stored = await self._load(transaction, service_name, lock=True)
            updated = self._restarted(
                ServiceSnapshot.model_validate(stored.snapshot_json)
            )
            stored.snapshot_json = updated.model_dump(mode="json")
            return updated.restart_count

    async def rollback_version(
        self,
        service_name: str,
        target_version: str,
        session: AsyncSession | None = None,
    ) -> str:
        async with self._transaction(session) as transaction:
            stored = await self._load(transaction, service_name)
            return self._rollback_version(
                ServiceSnapshot.model_validate(stored.snapshot_json),
                target_version,
                stored.generation,
            )

    async def rollback_deployment(
        self,
        service_name: str,
        target_version: str,
        session: AsyncSession | None = None,
        *,
        expected_version: str | None = None,
    ) -> None:
        async with self._transaction(session) as transaction:
            stored = await self._load(transaction, service_name, lock=True)
            updated = self._rolled_back(
                ServiceSnapshot.model_validate(stored.snapshot_json),
                target_version,
                stored.generation,
                expected_version,
            )
            stored.snapshot_json = updated.model_dump(mode="json")
