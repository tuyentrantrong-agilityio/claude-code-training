"""Background job worker: python -m app.jobs.worker"""

import asyncio
import contextlib
import logging
import signal
import socket
import time
import uuid
from datetime import timedelta
from functools import partial

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.log import bind, configure_logging, log_fields
from app.core.settings import get_settings
from app.db.models.org import Meeting
from app.db.models.public import Organization
from app.db.session import get_engine, get_sessionmaker, tenant_session
from app.jobs import handlers as _handlers  # noqa: F401  (registers the job handlers)
from app.jobs import queue
from app.jobs.reasons import JOB_FAILURE_REASON
from app.jobs.registry import (
    JobContext,
    NonRetryableJobError,
    UnknownJobKindError,
    dispatch,
)

logger = logging.getLogger(__name__)

SCHEDULE_CHECK_SECONDS = 60.0


class Worker:
    def __init__(
        self,
        worker_id: str | None = None,
        max_attempts: int | None = None,
        stale_after: timedelta | None = None,
    ) -> None:
        settings = get_settings()
        self.worker_id = worker_id or f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
        self.max_attempts = max_attempts or settings.job_max_attempts
        self.stale_after = stale_after or timedelta(seconds=settings.job_stale_after_seconds)
        self._stop = asyncio.Event()
        self._next_schedule = 0.0

    def stop(self) -> None:
        self._stop.set()

    async def _schemas(self) -> list[str]:
        async with get_sessionmaker()() as session:
            rows = await session.scalars(
                select(Organization.schema_name).order_by(Organization.name)
            )
            return list(rows)

    async def run_once(self) -> int:
        """Process at most one job per org schema; return how many were processed."""
        processed = 0
        for schema in await self._schemas():
            try:
                if await self._process_schema(schema):
                    processed += 1
            except Exception:
                logger.exception("worker error in schema %s", schema)
        return processed

    async def recover_stale(self) -> int:
        total = 0
        for schema in await self._schemas():
            try:
                async with tenant_session(schema) as session:
                    total += await queue.requeue_stale(session, self.stale_after)
            except Exception:
                logger.exception("stale recovery failed in schema %s", schema)
        if total:
            logger.warning("requeued %d stale job(s)", total)
        return total

    async def schedule_cleanups(self) -> int:
        """Queue the retention cleanup job for each org that is due; return how many."""
        settings = get_settings()
        if settings.recording_retention_days <= 0:
            return 0
        interval = timedelta(seconds=settings.cleanup_interval_seconds)
        queued = 0
        for schema in await self._schemas():
            try:
                async with tenant_session(schema) as session:
                    if await queue.enqueue_periodic(session, "cleanup", schema, interval):
                        queued += 1
            except Exception:
                logger.exception("could not schedule cleanup in schema %s", schema)
        return queued

    async def _process_schema(self, schema: str) -> bool:
        async with tenant_session(schema) as session:
            job = await queue.claim_next(session, self.worker_id)
        if job is None:
            return False
        job_id, kind = job.id, job.kind
        ctx = JobContext(
            schema_name=schema,
            job_id=job_id,
            meeting_id=job.meeting_id,
            document_id=job.document_id,
            session_factory=partial(tenant_session, schema),
            attempts=job.attempts,
            max_attempts=self.max_attempts,
        )
        started = time.perf_counter()
        with bind(job_id=job_id, meeting_id=job.meeting_id, org=schema):
            outcome = await self._run_job(ctx, kind, schema, job_id, started)
            if outcome is None:
                return True
            error, attempts_limit = outcome
            async with tenant_session(schema) as session:
                final = await queue.mark_failed(session, job_id, error, attempts_limit)
                if final and job.meeting_id is not None:
                    await self._fail_meeting(session, job.meeting_id, kind)
            if final:
                logger.error("job failed for good", extra=log_fields(kind=kind))
        return True

    async def _run_job(
        self, ctx: JobContext, kind: str, schema: str, job_id: uuid.UUID, started: float
    ) -> tuple[str, int] | None:
        """Run the handler; None on success, else (error text, max attempts to apply)."""
        max_attempts = self.max_attempts

        def fields(**more: object) -> dict[str, dict[str, object]]:
            ms = round((time.perf_counter() - started) * 1000, 1)
            return log_fields(kind=kind, attempt=ctx.attempts, duration_ms=ms, **more)

        logger.info("job started", extra=log_fields(kind=kind, attempt=ctx.attempts))
        try:
            await dispatch(kind, ctx)
        except UnknownJobKindError as exc:
            logger.error("job unknown kind", extra=fields())
            return str(exc), 0
        except NonRetryableJobError as exc:
            logger.error("job failed, not retryable", extra=fields(error=type(exc).__name__))
            return f"{type(exc).__name__}: {exc}", 0
        except Exception as exc:
            logger.error(
                "job attempt failed: %s",
                type(exc).__name__,
                exc_info=True,
                extra=fields(will_retry=ctx.attempts < max_attempts),
            )
            return f"{type(exc).__name__}: {exc}", max_attempts
        async with tenant_session(schema) as session:
            await queue.mark_succeeded(session, job_id)
        logger.info("job succeeded", extra=fields())
        return None

    @staticmethod
    async def _fail_meeting(session: AsyncSession, meeting_id: uuid.UUID, kind: str) -> None:
        """Safety net: a job that failed for good must not leave its meeting "processing".

        Handlers normally set a reason themselves; this covers errors they did not catch.
        The reason is a fixed short text, never the exception.
        """
        reason = JOB_FAILURE_REASON.get(kind)
        if reason is None:
            return
        await session.execute(
            update(Meeting)
            .where(Meeting.id == meeting_id, Meeting.status == "processing")
            .values(status="incomplete", error=reason)
        )

    async def run_forever(self, poll_interval: float | None = None) -> None:
        interval = (
            get_settings().worker_poll_interval_seconds if poll_interval is None else poll_interval
        )
        logger.info("worker %s started", self.worker_id)
        while not self._stop.is_set():
            try:
                await self.recover_stale()
                if time.monotonic() >= self._next_schedule:
                    self._next_schedule = time.monotonic() + SCHEDULE_CHECK_SECONDS
                    await self.schedule_cleanups()
                busy = await self.run_once()
            except Exception:
                logger.exception("worker loop error")
                busy = 0
            if busy:
                continue
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=interval)
        logger.info("worker %s stopped", self.worker_id)


async def _main() -> None:
    worker = Worker()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, worker.stop)
    try:
        await worker.run_forever()
    finally:
        await get_engine().dispose()


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    asyncio.run(_main())


if __name__ == "__main__":
    main()
