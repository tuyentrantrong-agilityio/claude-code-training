"""DELETE /me: what is removed, what stays for the organization, and the last-owner rule."""

import uuid
from pathlib import Path

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select, update

from app.core.settings import get_settings
from app.db.models.org import (
    Conversation,
    Document,
    FollowUp,
    Meeting,
    MeetingParticipant,
    Message,
)
from app.db.models.public import ApiToken, Invite, Membership, User
from app.db.models.public import Session as SessionRow
from app.db.session import get_sessionmaker, tenant_session
from app.services import tokens
from app.storage import get_storage
from tests.integration.conftest import (
    FakeGoogle,
    add_invite,
    add_member,
    csrf_headers,
    make_org,
    sign_in,
    use_session,
)
from tests.integration.test_ask import PLANNING, make_indexed, new_conversation
from tests.integration.test_documents import put_document

ME = "/api/v1/me"
CONFIRM = {"confirm": "delete my account"}


@pytest.fixture(autouse=True)
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path / "files"))


async def delete_me(
    client: AsyncClient, headers: dict[str, str], body: object = CONFIRM
) -> Response:
    return await client.request("DELETE", ME, json=body, headers=headers)


async def log_in(client: AsyncClient, google: FakeGoogle, email: str) -> dict[str, str]:
    await sign_in(client, google, email)
    return await csrf_headers(client)


async def count(model: type, *where: object) -> int:
    async with get_sessionmaker()() as db:
        stmt = select(func.count()).select_from(model)
        for clause in where:
            stmt = stmt.where(clause)  # type: ignore[arg-type]
        return int(await db.scalar(stmt) or 0)


async def test_wrong_or_missing_confirmation_changes_nothing(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org = await make_org("Acme")
    await add_member(org, "owner@example.com", "owner")
    await add_member(org, "bob@example.com")
    headers = await log_in(client, google, "bob@example.com")
    for body in ({"confirm": "yes"}, {"confirm": ""}, {"confirm": "DELETE MY ACCOUNT "}):
        response = await delete_me(client, headers, body)
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "confirmation_required"
    missing = await delete_me(client, headers, {})
    assert missing.status_code == 400
    assert missing.json()["error"]["code"] == "validation_error"
    assert (await client.get(ME)).status_code == 200
    assert await count(Membership, Membership.role == "member") == 1


async def test_delete_removes_private_data_and_keeps_shared_records(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org = await make_org("Acme")
    schema = org.schema_name
    await add_member(org, "owner@example.com", "owner")
    bob = await add_member(org, "bob@example.com")
    bob_headers = await log_in(client, google, "bob@example.com")
    first_session = client.cookies["recapz_session"]
    bob_headers = await log_in(client, google, "bob@example.com")  # a second session
    async with get_sessionmaker()() as db:
        for name in ("one", "two"):
            await tokens.create_token(db, bob, org.id, name, None)
        await db.commit()
    private = await put_document(schema, bob, "Bob private", b"my private notes here")
    shared = await put_document(schema, bob, "Team handbook", b"refund policy", visibility="org")
    async with tenant_session(schema) as session:
        private_key = await session.scalar(
            select(Document.storage_key).where(Document.id == private)
        )
        shared_key = await session.scalar(select(Document.storage_key).where(Document.id == shared))
    assert private_key and shared_key
    meeting = await make_indexed(schema, "Planning sync", PLANNING)
    async with tenant_session(schema) as session:
        await session.execute(update(Meeting).where(Meeting.id == meeting).values(owner_id=bob))
        await session.execute(
            update(MeetingParticipant)
            .where(
                MeetingParticipant.meeting_id == meeting, MeetingParticipant.display_name == "Maya"
            )
            .values(user_id=bob)
        )
        session.add(
            FollowUp(meeting_id=meeting, text="Send notes", owner_name="Maya", owner_user_id=bob)
        )
    conversation = await new_conversation(client, bob_headers)
    async with tenant_session(schema) as session:
        session.add(Message(conversation_id=uuid.UUID(conversation), role="user", text="hi"))

    response = await delete_me(client, bob_headers)
    assert response.status_code == 204
    cookie = response.headers["set-cookie"]
    assert "recapz_session=" in cookie and "Max-Age=0" in cookie

    # Sign-in material is gone.
    assert (await client.get(ME)).status_code == 401
    use_session(client, first_session)
    assert (await client.get(ME)).status_code == 401
    assert await count(SessionRow, SessionRow.user_id == bob) == 0
    assert await count(ApiToken, ApiToken.user_id == bob) == 0
    assert await count(Membership, Membership.user_id == bob) == 0
    # The user row is anonymized, not kept with personal data.
    async with get_sessionmaker()() as db:
        user = await db.get(User, bob)
    assert user is not None
    assert user.email == f"deleted-{bob}@deleted.invalid"
    assert (user.name, user.google_sub, user.last_sign_in_at) == ("Former member", None, None)
    # Private data is gone, including the stored file.
    storage = get_storage()
    assert not await storage.exists(private_key)
    assert await storage.exists(shared_key)
    async with tenant_session(schema) as session:
        assert await session.get(Document, private) is None
        assert await session.get(Document, shared) is not None
        assert await session.scalar(select(func.count()).select_from(Conversation)) == 0
        assert await session.scalar(select(func.count()).select_from(Message)) == 0
        kept = await session.get(Meeting, meeting)
        assert kept is not None and kept.owner_id == bob
        names = set(
            await session.scalars(
                select(MeetingParticipant.display_name).where(
                    MeetingParticipant.meeting_id == meeting
                )
            )
        )
        assert "Maya" not in names and "Former member" in names
        follow_up = await session.scalar(select(FollowUp))
        assert follow_up is not None and follow_up.owner_name == "Former member"

    # What the organization sees afterwards.
    owner_headers = await log_in(client, google, "owner@example.com")
    assert owner_headers
    docs = (await client.get("/api/v1/documents")).json()["items"]
    assert [(d["title"], d["owner_name"]) for d in docs] == [("Team handbook", "Former member")]
    assert (await client.get(f"/api/v1/meetings/{meeting}")).status_code == 200
    assert "bob@example.com" not in (await client.get("/api/v1/members")).text
    assert "bob@example.com" not in (await client.get("/api/v1/admin/members")).text


async def test_removed_account_cannot_use_its_tokens(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org = await make_org("Acme")
    await add_member(org, "owner@example.com", "owner")
    bob = await add_member(org, "bob@example.com")
    async with get_sessionmaker()() as db:
        created = await tokens.create_token(db, bob, org.id, "laptop", None)
        await db.commit()
    headers = await log_in(client, google, "bob@example.com")
    assert (await delete_me(client, headers)).status_code == 204
    async with get_sessionmaker()() as db:
        assert await tokens.authenticate(db, created.token) is None


async def test_only_owner_cannot_delete_but_one_of_two_owners_can(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org = await make_org("Acme")
    await add_member(org, "alice@example.com", "owner")
    await add_member(org, "bob@example.com")
    headers = await log_in(client, google, "alice@example.com")
    response = await delete_me(client, headers)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "last_owner"
    assert (await client.get(ME)).status_code == 200  # nothing was removed
    assert await count(Membership) == 2

    bob_id = (await client.get("/api/v1/admin/members")).json()
    bob_user = next(m["user_id"] for m in bob_id if m["email"] == "bob@example.com")
    promoted = await client.patch(
        f"/api/v1/admin/members/{bob_user}", json={"role": "owner"}, headers=headers
    )
    assert promoted.status_code == 200
    assert (await delete_me(client, headers)).status_code == 204
    assert await count(Membership) == 1


async def test_a_user_of_two_organizations_is_cleaned_in_both(
    client: AsyncClient, google: FakeGoogle
) -> None:
    one, two = await make_org("One"), await make_org("Two")
    carol = await add_member(one, "carol@example.com")
    async with get_sessionmaker()() as db:
        db.add(Membership(organization_id=two.id, user_id=carol, role="member"))
        await db.commit()
    await put_document(one.schema_name, carol, "In one", b"note one")
    await put_document(two.schema_name, carol, "In two", b"note two")
    headers = await log_in(client, google, "carol@example.com")
    assert (await delete_me(client, headers)).status_code == 204
    for schema in (one.schema_name, two.schema_name):
        async with tenant_session(schema) as session:
            assert await session.scalar(select(func.count()).select_from(Document)) == 0


async def test_the_email_can_be_invited_again_as_a_new_person(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org = await make_org("Acme")
    await add_member(org, "owner@example.com", "owner")
    old = await add_member(org, "bob@example.com")
    headers = await log_in(client, google, "bob@example.com")
    assert (await delete_me(client, headers)).status_code == 204
    await add_invite(org, "bob@example.com")
    assert (await sign_in(client, google, "bob@example.com")).status_code == 302
    me = (await client.get(ME)).json()
    assert me["user"]["email"] == "bob@example.com"
    assert me["user"]["id"] != str(old)
    async with get_sessionmaker()() as db:
        emails = list(await db.scalars(select(Invite.email)))
    assert "bob@example.com" in emails  # only the new invite carries the address


async def test_deleting_twice_is_not_possible(client: AsyncClient, google: FakeGoogle) -> None:
    org = await make_org("Acme")
    await add_member(org, "owner@example.com", "owner")
    await add_member(org, "bob@example.com")
    headers = await log_in(client, google, "bob@example.com")
    assert (await delete_me(client, headers)).status_code == 204
    assert (await delete_me(client, headers)).status_code == 401
