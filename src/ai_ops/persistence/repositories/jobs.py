from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ai_ops.domain.runs import RunState
from ai_ops.persistence.models import RunJob
from ai_ops.persistence.repositories.approvals import ApprovalRepository
from ai_ops.persistence.repositories.runs import RunRepository


@dataclass(frozen=True)
class Lease:
    run_id: UUID
    token: UUID
    sequence: int
    traceparent: str | None


class JobQueue:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def now(self) -> datetime:
        value = await self.session.scalar(select(func.clock_timestamp()))
        assert isinstance(value, datetime)
        return value

    async def claim(self, lease_seconds: float) -> Lease | None:
        now = await self.now()
        job = await self.session.scalar(
            select(RunJob)
            .where(
                or_(
                    and_(
                        RunJob.status.in_(("READY", "PAUSED")),
                        RunJob.available_at <= now,
                    ),
                    and_(RunJob.status == "LEASED", RunJob.leased_until <= now),
                )
            )
            .order_by(RunJob.available_at, RunJob.run_id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return None
        run = await RunRepository(self.session).get(job.run_id)
        assert run is not None
        job.status = "LEASED"
        job.lease_token = uuid4()
        job.leased_until = now + timedelta(seconds=lease_seconds)
        return Lease(run.id, job.lease_token, run.sequence_number, job.traceparent)

    async def valid(self, run_id: UUID, token: UUID) -> bool:
        return bool(
            await self.session.scalar(
                select(RunJob.run_id).where(
                    RunJob.run_id == run_id,
                    RunJob.status == "LEASED",
                    RunJob.lease_token == token,
                    RunJob.leased_until > func.clock_timestamp(),
                )
            )
        )

    async def heartbeat(self, lease: Lease, lease_seconds: float) -> bool:
        now = await self.now()
        updated = await self.session.scalar(
            update(RunJob)
            .where(
                RunJob.run_id == lease.run_id,
                RunJob.lease_token == lease.token,
                RunJob.leased_until > func.clock_timestamp(),
            )
            .values(leased_until=now + timedelta(seconds=lease_seconds))
            .returning(RunJob.run_id)
        )
        return updated is not None

    async def finish(self, lease: Lease, error: str | None) -> None:
        run = await RunRepository(self.session).get(lease.run_id, lock=True)
        job = await self.session.get(RunJob, lease.run_id, with_for_update=True)
        if run is None or job is None or job.lease_token != lease.token:
            return
        now = await self.now()
        if job.leased_until is None or job.leased_until <= now:
            return
        approval = (
            await ApprovalRepository(self.session).open_for_run(run.id)
            if run.current_state == RunState.AWAITING_APPROVAL
            else None
        )
        job.lease_token = None
        job.leased_until = None
        job.available_at = now
        if run.status != "ACTIVE":
            job.status = "DONE"
            job.failures = 0
            job.last_error = None
        elif run.current_state == RunState.AWAITING_APPROVAL:
            if approval is not None and approval.expires_at > now:
                job.status = "PAUSED"
                job.available_at = approval.expires_at
                job.failures = 0
                job.last_error = None
            else:
                self.retry(job, now, error or "ApprovalExpiryPending")
        elif error is not None and run.sequence_number == lease.sequence:
            self.retry(job, now, error)
        else:
            job.status = "READY"
            job.failures = 0
            job.last_error = None

    @staticmethod
    def retry(job: RunJob, now: datetime, error: str) -> None:
        job.failures += 1
        job.last_error = error
        job.status = "DEAD" if job.failures >= 5 else "READY"
        job.available_at = now + timedelta(seconds=min(2**job.failures, 30))

    async def approval_decided(self, run_id: UUID, approved: bool) -> None:
        job = await self.session.get(RunJob, run_id, with_for_update=True)
        if job is None or job.status == "LEASED":
            return
        job.status = "READY" if approved else "DONE"
        job.available_at = await self.now()
        job.failures = 0
        job.last_error = None
