"""Stage handlers are idempotent: running a stage again, or after a failure, adds no duplicates."""

import json
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update

from app.db.models.org import (
    FollowUp,
    Job,
    Meeting,
    MeetingParticipant,
    RecapItem,
    SearchChunk,
    TranscriptSegment,
)
from app.db.session import tenant_session
from app.jobs import queue
from app.jobs.handlers import decode as decode_handler
from app.jobs.handlers import index as index_handler
from app.jobs.handlers import recap as recap_handler
from app.jobs.handlers import transcribe as transcribe_handler
from app.jobs.reasons import DECODE_ERROR, TRANSCRIBE_ERROR
from app.jobs.worker import Worker
from app.providers.base import ProviderError
from app.providers.fakes import FakeBatchStt
from app.providers.types import Transcript
from tests.integration.conftest import FakeGoogle
from tests.integration.test_meetings import (  # noqa: F401  (autouse fixtures)
    MEETINGS,
    clean_jobs,
    jobs,
    make_wav,
    needs_ffmpeg,
    run_worker,
    signed_in,
    storage_dir,
    upload,
)
from tests.integration.test_recap_pipeline import FOLLOW_UPS, process, use_stt

pytestmark = needs_ffmpeg

Counts = dict[str, int]


async def counts(schema: str, meeting_id: str) -> Counts:
    mid = uuid.UUID(meeting_id)
    out: Counts = {}
    async with tenant_session(schema) as session:
        for model in (
            TranscriptSegment,
            MeetingParticipant,
            RecapItem,
            FollowUp,
            SearchChunk,
        ):
            out[model.__name__] = int(
                await session.scalar(
                    select(func.count()).select_from(model).where(model.meeting_id == mid)
                )
                or 0
            )
    return out


async def row_ids(schema: str, meeting_id: str, model: Any) -> set[uuid.UUID]:
    async with tenant_session(schema) as session:
        rows = await session.scalars(
            select(model.id).where(model.meeting_id == uuid.UUID(meeting_id))
        )
        return set(rows)


async def rerun(schema: str, meeting_id: str, kind: str, stage: str) -> None:
    """Put the meeting back at a stage and queue its job, as a retry or a language change does."""
    mid = uuid.UUID(meeting_id)
    async with tenant_session(schema) as session:
        await session.execute(
            update(Meeting)
            .where(Meeting.id == mid)
            .values(status="processing", stage=stage, error=None)
        )
        await queue.enqueue(session, kind, mid)


async def status_of(client: AsyncClient, meeting_id: str) -> dict[str, Any]:
    return dict((await client.get(f"{MEETINGS}/{meeting_id}")).json())


def fail_after(real: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
    """Wrap a database write so it runs and then fails, as a crash before the commit would."""

    async def wrapper(*args: Any, **kwargs: Any) -> None:
        await real(*args, **kwargs)
        raise RuntimeError("simulated crash after writing")

    return wrapper


async def test_every_stage_twice_gives_the_same_rows(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org, _, headers = await signed_in(client, google)
    schema = org.schema_name
    meeting_id = await process(client, headers)
    before = await counts(schema, meeting_id)
    assert before == {
        "TranscriptSegment": 8,
        "MeetingParticipant": 3,
        "RecapItem": before["RecapItem"],
        "FollowUp": 4,
        "SearchChunk": before["SearchChunk"],
    }
    assert before["RecapItem"] > 0 and before["SearchChunk"] > 0
    done = (await client.get(f"{MEETINGS}/{meeting_id}/recap")).json()["follow_ups"][0]["id"]
    await client.patch(f"{FOLLOW_UPS}/{done}", json={"state": "done"}, headers=headers)

    for kind, stage in (
        ("transcribe", "transcribing"),
        ("recap", "summarizing"),
        ("index", "filing"),
    ):
        await rerun(schema, meeting_id, kind, stage)
        await run_worker(3)  # the stage and what it queues
        assert await counts(schema, meeting_id) == before, kind
        assert (await status_of(client, meeting_id))["status"] == "ready", kind
    follow_ups = (await client.get(f"{MEETINGS}/{meeting_id}/recap")).json()["follow_ups"]
    assert [f["state"] for f in follow_ups].count("done") == 1  # the done one was kept


@pytest.mark.parametrize(
    ("kind", "stage", "module", "name", "model"),
    [
        ("transcribe", "transcribing", transcribe_handler, "_store_transcript", TranscriptSegment),
        ("recap", "summarizing", recap_handler, "replace_recap", RecapItem),
        ("index", "filing", index_handler, "replace_chunks", SearchChunk),
    ],
)
async def test_failure_after_writing_rolls_back_and_retry_adds_no_duplicates(
    client: AsyncClient,
    google: FakeGoogle,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    stage: str,
    module: Any,
    name: str,
    model: Any,
) -> None:
    org, _, headers = await signed_in(client, google)
    schema = org.schema_name
    meeting_id = await process(client, headers)
    before = await counts(schema, meeting_id)
    ids_before = await row_ids(schema, meeting_id, model)

    with monkeypatch.context() as patch:
        patch.setattr(module, name, fail_after(getattr(module, name)))
        await rerun(schema, meeting_id, kind, stage)
        await Worker(max_attempts=1).run_once()
    detail = await status_of(client, meeting_id)
    assert detail["status"] == "incomplete" and detail["stage"] == stage
    assert detail["error"] and "simulated" not in json.dumps(detail)  # a reason, not the trace
    # The write was rolled back: same rows, not a second copy.
    assert await counts(schema, meeting_id) == before
    assert await row_ids(schema, meeting_id, model) == ids_before
    assert (await jobs(schema))[-1] == (kind, "failed")

    retry = await client.post(f"{MEETINGS}/{meeting_id}/retry", headers=headers)
    assert retry.status_code == 200
    await run_worker(3)
    assert (await status_of(client, meeting_id))["status"] == "ready"
    assert await counts(schema, meeting_id) == before
    new_ids = await row_ids(schema, meeting_id, model)
    assert len(new_ids) == len(ids_before) and new_ids.isdisjoint(ids_before)  # replaced


async def test_failed_transcription_is_retried_from_the_upload(
    client: AsyncClient, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, _, headers = await signed_in(client, google)
    schema = org.schema_name
    stt = FakeBatchStt(fail_times=1, retryable=False)  # fails the first call only
    use_stt(monkeypatch, lambda: stt)
    meeting_id = (await upload(client, headers, make_wav(8))).json()["id"]
    await run_worker(2)  # decode, then the failing transcription
    detail = await status_of(client, meeting_id)
    assert (detail["status"], detail["stage"], detail["error"]) == (
        "incomplete",
        "transcribing",
        TRANSCRIBE_ERROR,
    )
    assert (await counts(schema, meeting_id))["TranscriptSegment"] == 0

    assert (await client.post(f"{MEETINGS}/{meeting_id}/retry", headers=headers)).status_code == 200
    await run_worker(3)
    assert (await status_of(client, meeting_id))["status"] == "ready"
    after = await counts(schema, meeting_id)
    assert (after["TranscriptSegment"], after["MeetingParticipant"], after["FollowUp"]) == (8, 3, 4)
    # Retrying again after success is refused, so nothing can be doubled by a double click.
    again = await client.post(f"{MEETINGS}/{meeting_id}/retry", headers=headers)
    assert again.status_code == 409 and again.json()["error"]["code"] == "not_retryable"


async def test_unexpected_error_still_ends_incomplete_without_leaking_it(
    client: AsyncClient, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, _, headers = await signed_in(client, google)
    schema = org.schema_name

    async def boom(source: Path, target: Path) -> int:
        raise RuntimeError("disk error at /srv/secret/path with key sk-secret-123")

    monkeypatch.setattr(decode_handler, "convert_to_wav", boom)
    meeting_id = (await upload(client, headers, make_wav(2))).json()["id"]
    await Worker(max_attempts=1).run_once()
    detail = await status_of(client, meeting_id)
    # The decode handler has no error guard of its own: the worker ends the meeting.
    assert (detail["status"], detail["stage"], detail["error"]) == (
        "incomplete",
        "uploading",
        DECODE_ERROR,
    )
    listed = (await client.get(MEETINGS, params={"status": "incomplete"})).json()
    for body in (json.dumps(detail), json.dumps(listed)):
        assert "secret" not in body and "RuntimeError" not in body
    async with tenant_session(schema) as session:
        last_error = await session.scalar(select(Job.last_error))
    assert last_error is not None and "RuntimeError" in last_error  # kept for the operator only


async def test_provider_error_text_is_not_shown_to_the_user(
    client: AsyncClient, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Rejecting(FakeBatchStt):
        async def transcribe(self, audio_path: Path, language: str) -> Transcript:
            raise ProviderError("401 invalid api key sk-live-abc123", retryable=False)

    use_stt(monkeypatch, Rejecting)
    _, _, headers = await signed_in(client, google)
    meeting_id = await process(client, headers, 2)
    detail = await status_of(client, meeting_id)
    assert detail["error"] == TRANSCRIBE_ERROR
    assert "sk-live" not in json.dumps(detail) and "abc123" not in json.dumps(detail)
