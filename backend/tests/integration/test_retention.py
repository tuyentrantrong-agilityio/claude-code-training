"""Recording retention (cleanup job) and deleting a meeting with everything that depends on it."""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update

from app.core.settings import get_settings
from app.db.models.org import (
    Citation,
    Conversation,
    FollowUp,
    Job,
    Meeting,
    MeetingParticipant,
    Message,
    RecapItem,
    Recording,
    SearchChunk,
    TranscriptSegment,
    UsageEvent,
)
from app.db.session import tenant_session
from app.jobs.worker import Worker
from app.storage import LocalStorage
from tests.integration.conftest import FakeGoogle
from tests.integration.test_meetings import (  # noqa: F401  (autouse fixtures)
    MEETINGS,
    clean_jobs,
    jobs,
    needs_ffmpeg,
    run_worker,
    signed_in,
)
from tests.integration.test_recap_pipeline import process

pytestmark = needs_ffmpeg


def root() -> Path:
    """Storage root of the current test (the autouse storage_dir fixture sets it)."""
    return Path(get_settings().storage_dir)


async def backdate(schema: str, meeting_id: str, days: int) -> None:
    async with tenant_session(schema) as session:
        await session.execute(
            update(Meeting)
            .where(Meeting.id == uuid.UUID(meeting_id))
            .values(started_at=datetime.now(UTC) - timedelta(days=days))
        )


async def recording_of(schema: str, meeting_id: str) -> Recording:
    async with tenant_session(schema) as session:
        row = await session.scalar(
            select(Recording).where(Recording.meeting_id == uuid.UUID(meeting_id))
        )
        assert row is not None
        return row


async def count(schema: str, model: type, meeting_id: str, column: str = "meeting_id") -> int:
    async with tenant_session(schema) as session:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(model)
                .where(getattr(model, column) == uuid.UUID(meeting_id))
            )
            or 0
        )


async def test_retention_is_off_by_default(client: AsyncClient, google: FakeGoogle) -> None:
    org, _, headers = await signed_in(client, google)
    assert get_settings().recording_retention_days == 0
    meeting_id = await process(client, headers)
    await backdate(org.schema_name, meeting_id, 3650)
    assert await Worker().schedule_cleanups() == 0
    assert all(kind != "cleanup" for kind, _ in await jobs(org.schema_name))
    assert (await recording_of(org.schema_name, meeting_id)).audio_expired_at is None
    assert (await client.get(f"{MEETINGS}/{meeting_id}/audio")).status_code == 200


async def test_cleanup_removes_old_audio_and_keeps_the_report(
    client: AsyncClient,
    google: FakeGoogle,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    org, _, headers = await signed_in(client, google)
    schema = org.schema_name
    monkeypatch.setattr(get_settings(), "recording_retention_days", 30)
    old_id = await process(client, headers)
    new_id = await process(client, headers)
    await backdate(schema, old_id, 40)
    await backdate(schema, new_id, 5)
    old_folder = root() / schema / old_id
    assert {p.name for p in old_folder.iterdir()} == {"original.wav", "audio.wav"}
    chunks_before = await count(schema, SearchChunk, old_id)
    assert chunks_before > 0

    assert await Worker().schedule_cleanups() == 1
    assert await Worker().schedule_cleanups() == 0  # already queued
    with caplog.at_level(logging.INFO, logger="app.jobs.handlers.cleanup"):
        await run_worker()
    assert "1 recording(s) expired, 2 file(s) deleted, 0 failed" in caplog.text
    assert ("cleanup", "succeeded") in await jobs(schema)

    # Files are gone for the old meeting only.
    assert not old_folder.exists()
    assert (root() / schema / new_id / "audio.wav").is_file()
    old = await recording_of(schema, old_id)
    assert (old.original_path, old.audio_path, old.audio_retention_days) == (None, None, 30)
    assert old.audio_expired_at is not None
    assert (await recording_of(schema, new_id)).audio_expired_at is None

    # Transcript, recap and search data stay.
    detail = (await client.get(f"{MEETINGS}/{old_id}")).json()
    assert (detail["status"], detail["audio_expired"], detail["audio_retention_days"]) == (
        "ready",
        True,
        30,
    )
    assert len((await client.get(f"{MEETINGS}/{old_id}/transcript")).json()["segments"]) == 8
    assert (await client.get(f"{MEETINGS}/{old_id}/recap")).json()["summary"]
    assert await count(schema, SearchChunk, old_id) == chunks_before
    fresh = (await client.get(f"{MEETINGS}/{new_id}")).json()
    assert (fresh["audio_expired"], fresh["audio_retention_days"]) == (False, None)

    # The player endpoint says the recording is gone.
    gone = await client.get(f"{MEETINGS}/{old_id}/audio")
    assert gone.status_code == 410 and gone.json()["error"]["code"] == "audio_expired"
    assert (await client.get(f"{MEETINGS}/{new_id}/audio")).status_code == 200

    # A second run finds nothing. The interval stops a new job until it has passed.
    assert await Worker().schedule_cleanups() == 0
    async with tenant_session(schema) as session:
        await session.execute(
            update(Job)
            .where(Job.kind == "cleanup")
            .values(created_at=func.now() - timedelta(days=1))
        )
    assert await Worker().schedule_cleanups() == 1
    with caplog.at_level(logging.INFO, logger="app.jobs.handlers.cleanup"):
        caplog.clear()
        await run_worker()
    assert "0 recording(s) expired" in caplog.text


async def test_cleanup_is_scheduled_once_across_workers(
    client: AsyncClient, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, _, _ = await signed_in(client, google)
    monkeypatch.setattr(get_settings(), "recording_retention_days", 7)
    queued = await asyncio.gather(*(Worker().schedule_cleanups() for _ in range(4)))
    assert sum(queued) == 1
    assert await jobs(org.schema_name) == [("cleanup", "queued")]


async def test_cleanup_skips_meetings_in_progress_and_retries_failed_deletes(
    client: AsyncClient, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, _, headers = await signed_in(client, google)
    schema = org.schema_name
    monkeypatch.setattr(get_settings(), "recording_retention_days", 1)
    done_id = await process(client, headers)
    busy_id = await process(client, headers)
    await backdate(schema, done_id, 10)
    await backdate(schema, busy_id, 10)
    async with tenant_session(schema) as session:  # still being processed
        await session.execute(
            update(Meeting).where(Meeting.id == uuid.UUID(busy_id)).values(status="processing")
        )

    original = LocalStorage.delete
    calls = {"failed": 0}

    async def flaky(self: LocalStorage, key: str) -> None:
        if key.endswith("original.wav") and calls["failed"] == 0:
            calls["failed"] += 1
            raise PermissionError("disk is read only")
        await original(self, key)

    monkeypatch.setattr(LocalStorage, "delete", flaky)
    assert await Worker().schedule_cleanups() == 1
    await run_worker()
    # The failed delete leaves the recording as it was, so the next run can try again.
    assert (await recording_of(schema, done_id)).audio_expired_at is None
    assert (await recording_of(schema, busy_id)).audio_expired_at is None
    async with tenant_session(schema) as session:
        await session.execute(
            update(Job)
            .where(Job.kind == "cleanup")
            .values(created_at=func.now() - timedelta(days=1))
        )
    assert await Worker().schedule_cleanups() == 1
    await run_worker()
    assert (await recording_of(schema, done_id)).audio_expired_at is not None
    assert (await recording_of(schema, busy_id)).audio_expired_at is None
    assert (root() / schema / busy_id / "audio.wav").is_file()


async def test_retry_and_language_change_need_the_audio_after_expiry(
    client: AsyncClient, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, _, headers = await signed_in(client, google)
    schema = org.schema_name
    monkeypatch.setattr(get_settings(), "recording_retention_days", 1)
    meeting_id = await process(client, headers)
    await backdate(schema, meeting_id, 10)
    await Worker().schedule_cleanups()
    await run_worker()
    assert (await recording_of(schema, meeting_id)).audio_expired_at is not None

    changed = await client.patch(
        f"{MEETINGS}/{meeting_id}", json={"language": "vi"}, headers=headers
    )
    assert changed.status_code == 409 and changed.json()["error"]["code"] == "recording_expired"

    async with tenant_session(schema) as session:
        await session.execute(
            update(Meeting)
            .where(Meeting.id == uuid.UUID(meeting_id))
            .values(status="incomplete", stage="transcribing")
        )
    retry = await client.post(f"{MEETINGS}/{meeting_id}/retry", headers=headers)
    assert retry.status_code == 409 and retry.json()["error"]["code"] == "recording_expired"
    # A later stage does not need the audio, so it can still run.
    async with tenant_session(schema) as session:
        await session.execute(
            update(Meeting).where(Meeting.id == uuid.UUID(meeting_id)).values(stage="summarizing")
        )
    assert (await client.post(f"{MEETINGS}/{meeting_id}/retry", headers=headers)).status_code == 200


async def test_delete_removes_files_and_every_dependent_row(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org, user_id, headers = await signed_in(client, google)
    schema = org.schema_name
    meeting_id = await process(client, headers)
    other_id = await process(client, headers)
    mid = uuid.UUID(meeting_id)
    async with tenant_session(schema) as session:
        chunk_id = await session.scalar(
            select(SearchChunk.id).where(SearchChunk.meeting_id == mid).limit(1)
        )
        conversation = Conversation(user_id=user_id, scope_meeting_id=mid, title="About it")
        session.add(conversation)
        await session.flush()
        message = Message(conversation_id=conversation.id, role="assistant", text="Answer")
        session.add(message)
        await session.flush()
        session.add(Citation(message_id=message.id, meeting_id=mid, chunk_id=chunk_id, seq=1))
        await session.flush()
        conversation_id = conversation.id
        usage_before = int(
            await session.scalar(
                select(func.count()).select_from(UsageEvent).where(UsageEvent.meeting_id == mid)
            )
            or 0
        )
    assert usage_before > 0
    for model in (
        TranscriptSegment,
        MeetingParticipant,
        RecapItem,
        FollowUp,
        SearchChunk,
        Citation,
    ):
        assert await count(schema, model, meeting_id) > 0, model

    assert (await client.delete(f"{MEETINGS}/{meeting_id}", headers=headers)).status_code == 204

    assert not (root() / schema / meeting_id).exists()
    assert (root() / schema / other_id / "audio.wav").is_file()
    for model in (
        TranscriptSegment,
        MeetingParticipant,
        RecapItem,
        FollowUp,
        SearchChunk,
        Citation,
        Recording,
        Job,
    ):
        assert await count(schema, model, meeting_id) == 0, model
    async with tenant_session(schema) as session:
        assert await session.get(Meeting, mid) is None
        # Usage events stay for cost reports, without the meeting id.
        assert (
            await session.scalar(
                select(func.count()).select_from(UsageEvent).where(UsageEvent.meeting_id == mid)
            )
            == 0
        )
        orphaned = await session.scalar(
            select(func.count()).select_from(UsageEvent).where(UsageEvent.meeting_id.is_(None))
        )
        assert orphaned == usage_before
        # The chat stays, only its scope is cleared.
        conversation_row = await session.get(Conversation, conversation_id)
        assert conversation_row is not None and conversation_row.scope_meeting_id is None
    # The other meeting is untouched.
    assert await count(schema, TranscriptSegment, other_id) == 8
    assert await count(schema, SearchChunk, other_id) > 0
