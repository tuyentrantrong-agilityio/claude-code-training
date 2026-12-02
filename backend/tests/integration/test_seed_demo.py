import asyncio
import shutil
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.settings import get_settings
from app.db.cli import main
from app.db.demo import DemoError, seed_demo
from app.db.models.org import Document, FollowUp, Job, Meeting, TranscriptSegment
from app.db.models.public import Membership, Organization, User
from app.db.session import get_engine, get_sessionmaker, reset_engine_cache, tenant_session
from app.providers.demo_script import SCRIPTS

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg and ffprobe are not installed",
)
OWNER = "demo@recapz.local"


@pytest.fixture(autouse=True)
def storage_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path / "recordings"))
    return tmp_path / "recordings"


async def schema_of(name: str = "Demo Team") -> str:
    async with get_sessionmaker()() as db:
        return str(
            await db.scalar(select(Organization.schema_name).where(Organization.name == name))
        )


async def test_seed_demo_creates_people_meetings_documents_and_follow_ups() -> None:
    result = await seed_demo("Demo Team", OWNER, "Demo Owner")
    assert not result.skipped
    assert (result.users, result.meetings, result.ready, result.incomplete) == (3, 4, 3, 1)
    assert (result.documents, result.follow_ups_done) == (2, 2)
    async with get_sessionmaker()() as db:
        roles = sorted((await db.scalars(select(Membership.role))).all())
        assert roles == ["member", "member", "owner"]
        owner = await db.scalar(select(User).where(User.email == OWNER))
        assert owner is not None and owner.name == "Demo Owner"
    async with tenant_session(await schema_of()) as session:
        meetings = list(await session.scalars(select(Meeting).order_by(Meeting.started_at.desc())))
        assert [m.language for m in meetings] == ["en", "en", "vi", "vi"]
        assert len({m.title for m in meetings}) == 4
        assert "Weekly product sync" in {m.title for m in meetings}
        starts = [m.started_at for m in meetings]
        assert all(s is not None for s in starts)
        assert starts[0] is not None and starts[-1] is not None
        assert (starts[0] - starts[-1]).days >= 7
        incomplete = [m for m in meetings if m.status == "incomplete"]
        assert len(incomplete) == 1
        assert (
            incomplete[0].error == "Transcription failed." and incomplete[0].stage == "transcribing"
        )
        # Every ready meeting has its own transcript, not the same eight lines.
        first_lines = set()
        for meeting in meetings:
            if meeting.status != "ready":
                continue
            assert meeting.summary
            text = list(
                await session.scalars(
                    select(TranscriptSegment.text)
                    .where(TranscriptSegment.meeting_id == meeting.id)
                    .order_by(TranscriptSegment.seq)
                )
            )
            assert len(text) == 8
            first_lines.add(text[0])
        assert len(first_lines) == 3
        docs = list(await session.scalars(select(Document).order_by(Document.title)))
        assert {(d.title, d.visibility, d.status) for d in docs} == {
            ("Release checklist", "org", "ready"),
            ("Meeting habits", "private", "ready"),
        }
        assert len({d.owner_id for d in docs}) == 2
        done = list(await session.scalars(select(FollowUp).where(FollowUp.state == "done")))
        assert len(done) == 2 and all(f.done_at is not None for f in done)
        assert any(f.owner_user_id == owner.id for f in await session.scalars(select(FollowUp)))
        # No job is left behind for a worker to repeat; the failed one stays as the reason.
        states = {j.state for j in await session.scalars(select(Job))}
        assert states <= {"succeeded", "failed"}


async def test_seed_demo_twice_changes_nothing() -> None:
    await seed_demo("Demo Team", OWNER, "Demo Owner")
    again = await seed_demo("Demo Team", OWNER, "Demo Owner")
    assert again.skipped and again.owner_email == OWNER
    async with get_sessionmaker()() as db:
        assert len((await db.scalars(select(Organization))).all()) == 1
        assert len((await db.scalars(select(User))).all()) == 3
    async with tenant_session(await schema_of()) as session:
        assert len((await session.scalars(select(Meeting))).all()) == 4
        assert len((await session.scalars(select(Document))).all()) == 2


async def test_seed_demo_uses_fake_providers_whatever_the_settings_say(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "provider_llm", "anthropic")
    monkeypatch.setattr(settings, "provider_stt_batch", "deepgram")
    monkeypatch.setattr(settings, "provider_embedding", "openai")
    result = await seed_demo("Demo Team", OWNER, "Demo Owner")
    assert result.ready == 3
    assert (settings.provider_llm, settings.provider_embedding) == ("anthropic", "openai")


async def test_seed_demo_refuses_outside_development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "app_env", "production")
    with pytest.raises(DemoError, match="APP_ENV"):
        await seed_demo("Demo Team", OWNER, "Demo Owner")
    async with get_sessionmaker()() as db:
        assert (await db.scalars(select(Organization))).all() == []


async def test_demo_owner_can_dev_login_and_see_the_data(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await seed_demo("Demo Team", OWNER, "Demo Owner")
    monkeypatch.setattr(get_settings(), "dev_login_enabled", True)
    assert (await client.post("/api/v1/auth/dev-login", json={"email": OWNER})).status_code == 204
    me = (await client.get("/api/v1/me")).json()
    assert me["role"] == "owner" and me["organization"]["name"] == "Demo Team"
    meetings = (await client.get("/api/v1/meetings")).json()
    assert meetings["meta"]["counts"] == {"processing": 0, "ready": 3, "incomplete": 1}
    documents = (await client.get("/api/v1/documents")).json()
    assert {d["title"] for d in documents["items"]} == {"Release checklist", "Meeting habits"}
    shared = (await client.get("/api/v1/documents", params={"scope": "shared"})).json()
    assert [d["title"] for d in shared["items"]] == ["Release checklist"]
    follow_ups = (await client.get("/api/v1/follow-ups", params={"state": "done"})).json()
    assert len(follow_ups["items"]) == 2


async def test_cli_seed_demo_prints_counts_and_is_safe_to_repeat(
    capsys: pytest.CaptureFixture[str],
) -> None:
    args = ["seed-demo", "--org", "Demo Team", "--owner-email", OWNER, "--owner-name", "Demo Owner"]
    for _ in range(2):
        # The CLI runs its own event loop, so it needs a fresh engine each time.
        await get_engine().dispose()
        reset_engine_cache()
        await asyncio.to_thread(main, args)
        reset_engine_cache()
    out = capsys.readouterr().out
    assert "meetings: 4 (3 ready, 1 incomplete)" in out
    assert "documents: 2 ready for Ask" in out
    assert "follow-ups:" in out and "(2 done)" in out
    assert "nothing was changed" in out
    assert out.count(f"Sign in with: {OWNER}") == 2
    assert len(SCRIPTS) >= 4
