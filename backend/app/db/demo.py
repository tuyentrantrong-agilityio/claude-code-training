"""Demo data for local walk-throughs: `python -m app.db.cli seed-demo`.

Everything goes through the real job handlers (decode, transcribe, recap, index and
index_document) run in this process with the fake providers, so no worker, no AI keys and
no network are needed. Short silent WAV files stand in for the recordings.
"""

import shutil
import tempfile
import uuid
import wave
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings, get_settings
from app.db.models.org import Document, FollowUp, Meeting, MeetingParticipant, Recording
from app.db.models.public import Membership, Organization, User
from app.db.orgs import create_organization
from app.db.session import get_sessionmaker, tenant_session
from app.jobs import handlers as _handlers  # noqa: F401  (registers the job handlers)
from app.jobs import queue
from app.jobs.reasons import TRANSCRIBE_ERROR
from app.jobs.registry import JobContext, dispatch
from app.providers.demo_script import SCRIPT_HINT_SUFFIX
from app.storage import document_key, get_storage, iter_file, meeting_key

WORKER_ID = "seed-demo"
FAKE_PROVIDER_FIELDS = (
    "provider_stt_batch",
    "provider_stt_stream",
    "provider_llm",
    "provider_embedding",
    "provider_tts",
)
FAILURE_NOTE = "Demo: the speech-to-text service did not answer."


class DemoError(Exception):
    """The demo data cannot be created; the message tells the user what to do."""


@dataclass(frozen=True)
class DemoMeeting:
    title: str
    language: str
    days_ago: int
    seconds: int
    variant: str  # fake transcript script, see app.providers.demo_script
    fail_at_transcribe: bool = False


@dataclass(frozen=True)
class DemoDocument:
    title: str
    filename: str
    visibility: str
    by_owner: bool  # False: uploaded by the first member
    text: str


# Vietnamese titles use unicode escapes to keep the source ASCII.
MEETINGS = (
    DemoMeeting("Weekly product sync", "en", 1, 150, "weekly"),
    DemoMeeting("Release planning", "en", 4, 200, "planning"),
    DemoMeeting("H\u1ecdp k\u1ebf ho\u1ea1ch sprint", "vi", 8, 180, "sprint"),
    DemoMeeting(
        "Duy\u1ec7t thi\u1ebft k\u1ebf dashboard", "vi", 12, 120, "design", fail_at_transcribe=True
    ),
)

RELEASE_CHECKLIST = """\
# Release checklist

## Before the release
- Freeze the scope on Friday. Anything not merged by then moves to the next release.
- Run the full regression suite and fix every failing test.
- Write the release note and share it with support and sales.

## Login and accounts
- The login bug with expired sessions must be fixed before the release candidate.
- Migrating old accounts needs a written migration plan that someone else reviews.

## Customer demo
- Prepare the demo slides one day before the demo.
- Use the demo workspace, never a real customer workspace.

## After the release
- Watch the error dashboard for the first day.
- Collect support tickets about exports and summarize the top complaints.
"""

MEETING_NOTES = """\
# How we run meetings

## Before the meeting
- Add an agenda with the topics and the owner of each topic.
- Upload the recording to Recapz when the meeting is over.

## During the meeting
- Say the name of the person who owns each action item.
- Ask questions out loud so they show up in the recap.

## After the meeting
- Read the recap and fix the summary if it misses something.
- Mark follow-ups as done when they are finished.
- Use Ask to find decisions from older meetings, and open the cited moment to check them.
"""

DOCUMENTS = (
    DemoDocument("Release checklist", "release-checklist.md", "org", False, RELEASE_CHECKLIST),
    DemoDocument("Meeting habits", "meeting-habits.md", "private", True, MEETING_NOTES),
)

DONE_FOLLOW_UPS = 2  # follow-ups marked done, taken from the newest meetings


@dataclass
class DemoResult:
    organization: Organization | None = None
    skipped: bool = False
    owner_email: str = ""
    users: int = 0
    meetings: int = 0
    ready: int = 0
    incomplete: int = 0
    documents: int = 0
    follow_ups: int = 0
    follow_ups_done: int = 0
    notes: list[str] = field(default_factory=list)


@contextmanager
def fake_providers() -> Iterator[None]:
    """Use the fake providers for the block, whatever .env says; restore them afterwards."""
    settings = get_settings()
    saved = {name: getattr(settings, name) for name in FAKE_PROVIDER_FIELDS}
    for name in FAKE_PROVIDER_FIELDS:
        setattr(settings, name, "fake")
    try:
        yield
    finally:
        for name, value in saved.items():
            setattr(settings, name, value)


def write_silent_wav(path: Path, seconds: int) -> None:
    """A small mono 8 kHz 8-bit WAV of silence; the fake speech-to-text only needs its length."""
    rate = 8_000
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(1)
        wav.setframerate(rate)
        for _ in range(seconds):
            wav.writeframes(b"\x80" * rate)


def _check_tools(settings: Settings) -> None:
    for name in (settings.ffmpeg_path, settings.ffprobe_path):
        if shutil.which(name) is None:
            raise DemoError(
                f"{name!r} was not found. Install ffmpeg (it includes ffprobe) or set "
                "FFMPEG_PATH and FFPROBE_PATH, then run seed-demo again."
            )


async def _get_or_create_user(session: AsyncSession, email: str, name: str) -> User:
    user = await session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, name=name)
        session.add(user)
        await session.flush()
    return user


async def _add_people(
    org: Organization, owner_email: str, owner_name: str
) -> tuple[User, list[User]]:
    """The active owner and two members; existing users and memberships are kept."""
    domain = owner_email.split("@", 1)[1] if "@" in owner_email else "recapz.local"
    members = (("maya", "Maya Chen"), ("linh", "Linh Tr\u1ea7n"))
    async with get_sessionmaker()() as session, session.begin():
        owner = await _get_or_create_user(session, owner_email, owner_name)
        other = await session.scalar(
            select(Membership.organization_id).where(
                Membership.user_id == owner.id, Membership.organization_id != org.id
            )
        )
        if other is not None:
            raise DemoError(
                f"{owner_email} already belongs to another organization. "
                "Use a different --owner-email."
            )
        people = [(owner, "owner")] + [
            (await _get_or_create_user(session, f"{local}@{domain}", name), "member")
            for local, name in members
        ]
        for user, role in people:
            if await session.get(Membership, (org.id, user.id)) is None:
                session.add(Membership(organization_id=org.id, user_id=user.id, role=role))
    return owner, [user for user, _ in people[1:]]


async def _has_data(schema: str) -> bool:
    async with tenant_session(schema) as session:
        meetings = await session.scalar(select(func.count()).select_from(Meeting))
        documents = await session.scalar(select(func.count()).select_from(Document))
    return bool(meetings or documents)


async def _create_meeting(
    schema: str, owner: User, spec: DemoMeeting, started_at: datetime
) -> uuid.UUID:
    meeting_id = uuid.uuid4()
    key = meeting_key(schema, meeting_id, "original.wav")
    with tempfile.TemporaryDirectory(prefix="recapz-demo-") as tmp:
        wav = Path(tmp) / "original.wav"
        write_silent_wav(wav, spec.seconds)
        size = await get_storage().save(iter_file(wav), key)
    async with tenant_session(schema) as session:
        session.add(
            Meeting(
                id=meeting_id,
                title=spec.title,
                source="upload",
                platform="file",
                language=spec.language,
                status="processing",
                stage="uploading",
                started_at=started_at,
                owner_id=owner.id,
            )
        )
        await session.flush()
        session.add(
            Recording(
                meeting_id=meeting_id, original_path=key, mime_type="audio/wav", size_bytes=size
            )
        )
        await session.flush()
        await queue.enqueue(session, "decode", meeting_id)
    return meeting_id


async def _create_document(schema: str, owner: User, spec: DemoDocument) -> uuid.UUID:
    document_id = uuid.uuid4()
    key = document_key(schema, document_id, "original.md")
    data = spec.text.encode("utf-8")
    with tempfile.TemporaryDirectory(prefix="recapz-demo-") as tmp:
        path = Path(tmp) / "original.md"
        path.write_bytes(data)
        await get_storage().save(iter_file(path), key)
    async with tenant_session(schema) as session:
        session.add(
            Document(
                id=document_id,
                title=spec.title,
                filename=spec.filename,
                mime_type="text/markdown",
                size_bytes=len(data),
                storage_key=key,
                owner_id=owner.id,
                visibility=spec.visibility,
                status="processing",
            )
        )
        await session.flush()
        await queue.enqueue(session, "index_document", document_id=document_id)
    return document_id


async def _link_speakers(schema: str, meeting_id: uuid.UUID, people: list[User]) -> None:
    """Name Speaker 1..3 after the three members so follow-ups get real owners."""
    async with tenant_session(schema) as session:
        for number, user in enumerate(people, 1):
            await session.execute(
                update(MeetingParticipant)
                .where(
                    MeetingParticipant.meeting_id == meeting_id,
                    MeetingParticipant.speaker_label == f"Speaker {number}",
                )
                .values(display_name=user.name, user_id=user.id)
            )


async def _run_jobs(
    schema: str,
    variants: dict[uuid.UUID, str],
    failing: set[uuid.UUID],
    people: list[User],
) -> None:
    """Run the queued jobs of this organization one by one until none is left."""
    while True:
        async with tenant_session(schema) as session:
            job = await queue.claim_next(session, WORKER_ID)
            if job is None:
                return
            job_id, kind = job.id, job.kind
            meeting_id, document_id, attempts = job.meeting_id, job.document_id, job.attempts
        if kind == "transcribe" and meeting_id in failing:
            # Leave this meeting Incomplete, as if the provider had failed for good.
            async with tenant_session(schema) as session:
                await queue.mark_failed(session, job_id, FAILURE_NOTE, max_attempts=attempts)
                await session.execute(
                    update(Meeting)
                    .where(Meeting.id == meeting_id)
                    .values(status="incomplete", error=TRANSCRIBE_ERROR)
                )
            continue
        ctx = JobContext(
            schema_name=schema,
            job_id=job_id,
            meeting_id=meeting_id,
            document_id=document_id,
            session_factory=partial(tenant_session, schema),
            attempts=attempts,
            max_attempts=attempts,
        )
        try:
            await dispatch(kind, ctx)
        except Exception as exc:
            raise DemoError(f"the {kind} job failed: {type(exc).__name__}: {exc}") from exc
        async with tenant_session(schema) as session:
            await queue.mark_succeeded(session, job_id)
        if kind == "decode" and meeting_id is not None:
            audio = get_storage().open(meeting_key(schema, meeting_id, "audio.wav"))
            hint = audio.with_name(audio.name + SCRIPT_HINT_SUFFIX)
            hint.write_text(variants[meeting_id], encoding="utf-8")
        elif kind == "transcribe" and meeting_id is not None:
            await _link_speakers(schema, meeting_id, people)


async def _mark_some_done(schema: str, count: int) -> int:
    """Mark follow-ups done, one per meeting, starting with the newest meetings."""
    done = 0
    async with tenant_session(schema) as session:
        meetings = await session.scalars(
            select(Meeting.id)
            .where(Meeting.status == "ready")
            .order_by(Meeting.started_at.desc())
            .limit(count)
        )
        for meeting_id in list(meetings):
            follow_up = await session.scalar(
                select(FollowUp)
                .where(FollowUp.meeting_id == meeting_id, FollowUp.state == "open")
                .order_by(FollowUp.created_at)
                .limit(1)
            )
            if follow_up is not None:
                follow_up.state, follow_up.done_at = "done", datetime.now(UTC)
                done += 1
    return done


async def _count(schema: str) -> DemoResult:
    result = DemoResult()
    async with tenant_session(schema) as session:
        for status, total in await session.execute(
            select(Meeting.status, func.count()).group_by(Meeting.status)
        ):
            result.meetings += total
            if status == "ready":
                result.ready = total
            elif status == "incomplete":
                result.incomplete = total
        result.documents = (
            await session.scalar(
                select(func.count()).select_from(Document).where(Document.status == "ready")
            )
            or 0
        )
        result.follow_ups = await session.scalar(select(func.count()).select_from(FollowUp)) or 0
        result.follow_ups_done = (
            await session.scalar(
                select(func.count()).select_from(FollowUp).where(FollowUp.state == "done")
            )
            or 0
        )
    return result


async def seed_demo(org_name: str, owner_email: str, owner_name: str) -> DemoResult:
    """Create the demo organization with people, meetings and documents.

    When the organization already has meetings or documents nothing is changed and the
    result has skipped=True.
    """
    settings = get_settings()
    if settings.app_env != "development":
        raise DemoError("seed-demo only runs when APP_ENV is development.")
    email = owner_email.strip().lower()
    async with get_sessionmaker()() as session:
        org = await session.scalar(
            select(Organization)
            .where(Organization.name == org_name)
            .order_by(Organization.created_at)
        )
    if org is not None and await _has_data(org.schema_name):
        return DemoResult(organization=org, skipped=True, owner_email=email)
    _check_tools(settings)
    if org is None:
        org = await create_organization(org_name)
    schema = org.schema_name
    owner, members = await _add_people(org, email, owner_name)
    people = [owner, *members]
    with fake_providers():
        now = datetime.now(UTC).replace(hour=9, minute=30, second=0, microsecond=0)
        variants: dict[uuid.UUID, str] = {}
        failing: set[uuid.UUID] = set()
        for spec in MEETINGS:
            meeting_id = await _create_meeting(
                schema, owner, spec, now - timedelta(days=spec.days_ago)
            )
            variants[meeting_id] = spec.variant
            if spec.fail_at_transcribe:
                failing.add(meeting_id)
        for doc in DOCUMENTS:
            await _create_document(schema, owner if doc.by_owner else members[0], doc)
        await _run_jobs(schema, variants, failing, people)
    await _mark_some_done(schema, DONE_FOLLOW_UPS)
    result = await _count(schema)
    result.organization = org
    result.owner_email = email
    result.users = len(people)
    return result
