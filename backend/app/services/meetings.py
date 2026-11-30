"""Meeting queries and serialization shared by the meetings routes."""

import base64
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import ColumnElement, delete, func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentSession
from app.core.errors import AppError
from app.db.models.org import Job, Meeting, MeetingParticipant, Recording, UsageEvent
from app.jobs import queue
from app.storage import get_storage

logger = logging.getLogger(__name__)

STATUSES = ("processing", "ready", "incomplete")
PREVIEW_LENGTH = 160
# Stage that failed -> job that runs it again.
STAGE_JOB = {
    "uploading": "decode",
    "transcribing": "transcribe",
    "summarizing": "recap",
    "filing": "index",
}


# Stages that read the stored audio; they cannot run again once retention removed it.
AUDIO_STAGES = ("uploading", "transcribing")


class ParticipantOut(BaseModel):
    id: str
    display_name: str | None


class MeetingOut(BaseModel):
    id: str
    title: str
    status: str
    stage: str | None
    error: str | None
    source: str
    platform: str
    language: str
    started_at: datetime | None
    duration_ms: int | None
    summary_preview: str | None
    participants: list[ParticipantOut]
    folder: None = None


class MeetingDetailOut(MeetingOut):
    summary: str | None
    summary_edited_at: datetime | None
    audio_expired: bool = False
    audio_retention_days: int | None = None  # the limit that removed the recording
    can_change_language: bool = False


def meeting_not_found() -> AppError:
    return AppError("meeting_not_found", "Meeting not found.", status_code=404)


async def get_meeting(session: AsyncSession, meeting_id: uuid.UUID) -> Meeting:
    meeting = await session.scalar(
        select(Meeting).where(Meeting.id == meeting_id, Meeting.deleted_at.is_(None))
    )
    if meeting is None:
        raise meeting_not_found()
    return meeting


async def participants_for(
    session: AsyncSession, meeting_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[ParticipantOut]]:
    result: dict[uuid.UUID, list[ParticipantOut]] = {mid: [] for mid in meeting_ids}
    if not meeting_ids:
        return result
    rows = await session.scalars(
        select(MeetingParticipant)
        .where(MeetingParticipant.meeting_id.in_(meeting_ids))
        .order_by(MeetingParticipant.created_at, MeetingParticipant.id)
    )
    for row in rows:
        result[row.meeting_id].append(
            ParticipantOut(id=str(row.id), display_name=row.display_name or row.speaker_label)
        )
    return result


def _fields(meeting: Meeting, participants: list[ParticipantOut]) -> dict[str, Any]:
    summary = meeting.summary
    preview = None
    if summary:
        preview = summary if len(summary) <= PREVIEW_LENGTH else summary[:PREVIEW_LENGTH] + "..."
    return {
        "id": str(meeting.id),
        "title": meeting.title,
        "status": meeting.status,
        "stage": meeting.stage,
        "error": meeting.error,
        "source": meeting.source,
        "platform": meeting.platform,
        "language": meeting.language,
        "started_at": meeting.started_at,
        "duration_ms": meeting.duration_ms,
        "summary_preview": preview,
        "participants": participants,
    }


def to_summary(meeting: Meeting, participants: list[ParticipantOut]) -> MeetingOut:
    return MeetingOut(**_fields(meeting, participants))


def to_detail(
    meeting: Meeting,
    participants: list[ParticipantOut],
    recording: Recording | None = None,
    can_change_language: bool = False,
) -> MeetingDetailOut:
    expired = recording is not None and recording.audio_expired_at is not None
    return MeetingDetailOut(
        **_fields(meeting, participants),
        summary=meeting.summary,
        summary_edited_at=meeting.summary_edited_at,
        audio_expired=expired,
        audio_retention_days=recording.audio_retention_days if recording and expired else None,
        can_change_language=can_change_language,
    )


def can_change_language(meeting: Meeting, current: CurrentSession) -> bool:
    """The meeting owner (uploader) and organization owners may change the language."""
    return current.role == "owner" or meeting.owner_id == current.user.id


async def get_recording(session: AsyncSession, meeting_id: uuid.UUID) -> Recording | None:
    return await session.scalar(select(Recording).where(Recording.meeting_id == meeting_id))


async def detail_for(
    session: AsyncSession, meeting: Meeting, current: CurrentSession
) -> MeetingDetailOut:
    people = await participants_for(session, [meeting.id])
    return to_detail(
        meeting,
        people[meeting.id],
        await get_recording(session, meeting.id),
        can_change_language(meeting, current),
    )


async def delete_meeting_rows(session: AsyncSession, meeting_id: uuid.UUID) -> list[str]:
    """Delete the meeting and everything that depends on it; return the stored file keys.

    Cascades remove segments, participants, recap items, follow-ups, search chunks,
    citations, jobs and the recording row. Conversations keep their messages (the scope
    becomes empty). Usage events are kept for cost reports, without the meeting id.
    """
    recording = await get_recording(session, meeting_id)
    keys = [k for k in (recording.original_path, recording.audio_path) if k] if recording else []
    await session.execute(
        update(UsageEvent).where(UsageEvent.meeting_id == meeting_id).values(meeting_id=None)
    )
    await session.execute(delete(Meeting).where(Meeting.id == meeting_id))
    return keys


async def delete_files(keys: list[str]) -> None:
    """Remove stored files after the rows are gone; a failure is logged, not raised."""
    storage = get_storage()
    for key in keys:
        try:
            await storage.delete(key)
        except OSError:
            logger.warning("could not delete stored file %s", key)


def sort_key() -> ColumnElement[datetime]:
    return func.coalesce(Meeting.started_at, Meeting.created_at)


def encode_cursor(when: datetime, meeting_id: uuid.UUID) -> str:
    raw = json.dumps({"t": when.isoformat(), "id": str(meeting_id)})
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        when = datetime.fromisoformat(data["t"])
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        return when, uuid.UUID(data["id"])
    except (ValueError, KeyError, TypeError) as exc:
        raise AppError("validation_error", "Invalid cursor", status_code=400) from exc


async def list_meetings(
    session: AsyncSession, status: str | None, q: str | None, limit: int, cursor: str | None
) -> dict[str, Any]:
    base: list[ColumnElement[bool]] = [Meeting.deleted_at.is_(None)]
    if q:
        base.append(Meeting.title.icontains(q, autoescape=True))
    counts = dict.fromkeys(STATUSES, 0)
    count_rows = await session.execute(
        select(Meeting.status, func.count()).where(*base).group_by(Meeting.status)
    )
    for name, total in count_rows:
        counts[name] = total
    stmt = select(Meeting).where(*base)
    if status:
        stmt = stmt.where(Meeting.status == status)
    if cursor:
        when, last_id = decode_cursor(cursor)
        stmt = stmt.where(tuple_(sort_key(), Meeting.id) < tuple_(when, last_id))
    stmt = stmt.order_by(sort_key().desc(), Meeting.id.desc()).limit(limit + 1)
    rows = list((await session.scalars(stmt)).all())
    page = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        last = page[-1]
        next_cursor = encode_cursor(last.started_at or last.created_at, last.id)
    people = await participants_for(session, [m.id for m in page])
    return {
        "items": [to_summary(m, people[m.id]) for m in page],
        "next_cursor": next_cursor,
        "meta": {"counts": counts},
    }


async def has_active_job(session: AsyncSession, meeting_id: uuid.UUID) -> bool:
    found = await session.scalar(
        select(Job.id)
        .where(Job.meeting_id == meeting_id, Job.state.in_(("queued", "running")))
        .limit(1)
    )
    return found is not None


def recording_expired() -> AppError:
    return AppError(
        "recording_expired",
        "The recording was deleted, so this step cannot run again.",
        status_code=409,
    )


async def change_language(
    session: AsyncSession, meeting: Meeting, language: str, current: CurrentSession
) -> None:
    """Switch the meeting language and run transcribe, recap and index again."""
    if not can_change_language(meeting, current):
        raise AppError(
            "owner_only", "Only the meeting owner can change the language.", status_code=403
        )
    if meeting.status == "processing" or await has_active_job(session, meeting.id):
        raise AppError("stage_already_running", "This meeting is still processing.", 409)
    recording = await get_recording(session, meeting.id)
    if recording is not None and recording.audio_expired_at is not None:
        raise recording_expired()
    if recording is None or not recording.audio_path:
        raise AppError("audio_not_ready", "The audio is not ready yet.", status_code=409)
    meeting.language = language
    meeting.status, meeting.stage, meeting.error = "processing", "transcribing", None
    await session.flush()
    await queue.enqueue(session, "transcribe", meeting.id)
