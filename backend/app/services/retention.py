"""Recording retention: remove the audio files of old meetings, keep transcript and recap."""

import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.org import Meeting, Recording
from app.storage import Storage

logger = logging.getLogger(__name__)

SessionOpener = Callable[[], AbstractAsyncContextManager[AsyncSession]]


@dataclass
class ExpireResult:
    recordings: int = 0
    files: int = 0
    failed: int = 0


async def due_recordings(
    session: AsyncSession, days: int, limit: int, skip: set[uuid.UUID]
) -> list[tuple[uuid.UUID, list[str]]]:
    """Recordings older than the limit that still have files; meetings in progress are left."""
    stmt = (
        select(Recording.id, Recording.original_path, Recording.audio_path)
        .join(Meeting, Meeting.id == Recording.meeting_id)
        .where(
            Recording.audio_expired_at.is_(None),
            Meeting.status != "processing",
            func.coalesce(Meeting.started_at, Meeting.created_at)
            < func.now() - timedelta(days=days),
        )
        .order_by(Recording.created_at, Recording.id)
        .limit(limit)
    )
    if skip:
        stmt = stmt.where(Recording.id.notin_(skip))
    rows = (await session.execute(stmt)).all()
    return [(rid, [k for k in (orig, audio) if k]) for rid, orig, audio in rows]


async def mark_expired(session: AsyncSession, recording_id: uuid.UUID, days: int) -> None:
    await session.execute(
        update(Recording)
        .where(Recording.id == recording_id)
        .values(
            original_path=None,
            audio_path=None,
            audio_expired_at=func.now(),
            audio_retention_days=days,
        )
    )


async def expire_recordings(
    open_session: SessionOpener, storage: Storage, days: int, batch_size: int
) -> ExpireResult:
    """Delete the files of every recording past the limit, batch by batch.

    A file that cannot be deleted leaves its recording untouched, so the next run tries
    again. Each batch commits on its own, so a crash loses at most one batch of marks (the
    files are already gone and deleting a missing file is not an error).
    """
    result = ExpireResult()
    skipped: set[uuid.UUID] = set()
    while True:
        async with open_session() as session:
            batch = await due_recordings(session, days, batch_size, skipped)
        if not batch:
            return result
        done: list[uuid.UUID] = []
        for recording_id, keys in batch:
            try:
                for key in keys:
                    await storage.delete(key)
            except OSError:
                logger.warning("retention: could not delete files of recording %s", recording_id)
                skipped.add(recording_id)
                result.failed += 1
                continue
            result.files += len(keys)
            done.append(recording_id)
        async with open_session() as session:
            for recording_id in done:
                await mark_expired(session, recording_id, days)
        result.recordings += len(done)
