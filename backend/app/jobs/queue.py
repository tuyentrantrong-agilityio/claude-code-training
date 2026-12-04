"""Job queue primitives. Every function runs inside an org tenant session."""

import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.log import log_fields
from app.db.models.org import Job

logger = logging.getLogger(__name__)

BACKOFF_BASE_SECONDS = 5.0
BACKOFF_CAP_SECONDS = 600.0
MAX_ERROR_LENGTH = 2000


def backoff_seconds(attempts: int) -> float:
    """Delay before the next try: base * 2**(attempts-1), capped."""
    exponent = max(attempts, 1) - 1
    return float(min(BACKOFF_BASE_SECONDS * 2**exponent, BACKOFF_CAP_SECONDS))


def truncate_error(error: str) -> str:
    return error[:MAX_ERROR_LENGTH]


async def enqueue(
    session: AsyncSession,
    kind: str,
    meeting_id: uuid.UUID | None = None,
    run_after: datetime | None = None,
    document_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """Insert a queued job, or return the id of the active job with the same key.

    The key is (meeting_id, kind), or (document_id, kind) for a document job. The partial
    unique indexes only cover rows with that id, so jobs without one are never deduplicated.
    """
    values: dict[str, object] = {"kind": kind, "meeting_id": meeting_id}
    if document_id is not None:
        values["document_id"] = document_id
    if run_after is not None:
        values["run_after"] = run_after
    stmt = (
        insert(Job)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[Job.document_id, Job.kind]
            if document_id is not None
            else [Job.meeting_id, Job.kind],
            index_where=text("state IN ('queued', 'running')"),
        )
        .returning(Job.id)
    )
    while True:
        job_id = await session.scalar(stmt)
        if job_id is not None:
            logger.info(
                "job queued",
                extra=log_fields(
                    job_id=str(job_id),
                    kind=kind,
                    meeting_id=str(meeting_id) if meeting_id else None,
                ),
            )
            return job_id
        # Conflict: look up the active job. It may finish in between, so retry.
        existing = await session.scalar(
            select(Job.id).where(
                Job.meeting_id == meeting_id,
                Job.document_id == document_id
                if document_id is not None
                else Job.document_id.is_(None),
                Job.kind == kind,
                Job.state.in_(("queued", "running")),
            )
        )
        if existing is not None:
            return existing


async def claim_next(session: AsyncSession, worker_id: str) -> Job | None:
    """Lock the oldest due job and mark it running; None when nothing is due."""
    job = await session.scalar(
        select(Job)
        .where(Job.state == "queued", Job.run_after <= func.now())
        .order_by(Job.run_after)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        return None
    await session.execute(
        update(Job)
        .where(Job.id == job.id)
        .values(
            state="running",
            locked_by=worker_id,
            locked_at=func.now(),
            attempts=Job.attempts + 1,
        )
    )
    await session.refresh(job)
    return job


async def mark_succeeded(session: AsyncSession, job_id: uuid.UUID) -> None:
    await session.execute(
        update(Job)
        .where(Job.id == job_id)
        .values(state="succeeded", locked_by=None, locked_at=None)
    )


async def mark_failed(
    session: AsyncSession, job_id: uuid.UUID, error: str, max_attempts: int
) -> bool:
    """Retry with backoff while attempts remain, otherwise fail for good.

    Returns True when the job failed for good.
    """
    attempts = await session.scalar(select(Job.attempts).where(Job.id == job_id))
    if attempts is None:
        return False
    values: dict[str, object] = {
        "last_error": truncate_error(error),
        "locked_by": None,
        "locked_at": None,
    }
    final = attempts >= max_attempts
    if final:
        values["state"] = "failed"
    else:
        values["state"] = "queued"
        values["run_after"] = func.now() + timedelta(seconds=backoff_seconds(attempts))
    await session.execute(update(Job).where(Job.id == job_id).values(**values))
    return final


async def requeue_stale(session: AsyncSession, older_than: timedelta) -> int:
    """Return jobs stuck in running (crashed worker) to the queue."""
    result = await session.execute(
        update(Job)
        .where(Job.state == "running", Job.locked_at < func.now() - older_than)
        .values(state="queued", locked_by=None, locked_at=None)
    )
    return int(result.rowcount)  # type: ignore[attr-defined]


async def enqueue_periodic(
    session: AsyncSession, kind: str, scope: str, interval: timedelta
) -> uuid.UUID | None:
    """Queue a job without a meeting at most once per interval, across all workers.

    The advisory lock (held until the transaction ends) makes the check and the insert
    one step, so two workers cannot both schedule it. Returns None when it is not due.
    """
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"{kind}:{scope}"))))
    recent = await session.scalar(
        select(Job.id)
        .where(
            Job.kind == kind,
            Job.meeting_id.is_(None),
            or_(
                Job.state.in_(("queued", "running")),
                Job.created_at > func.now() - interval,
            ),
        )
        .limit(1)
    )
    if recent is not None:
        return None
    return await session.scalar(insert(Job).values(kind=kind).returning(Job.id))
